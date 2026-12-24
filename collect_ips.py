import ipaddress
import os
import re
import sys
from pathlib import Path

import requests
from bs4 import BeautifulSoup
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

# 目标源站：按优先级排序，抓取结果会按顺序去重合并
SOURCES = [
    {
        "name": "微测网 wetest.vip",
        "url": "https://www.wetest.vip/page/cloudflare/address_v4.html",
    },
    {
        "name": "ip.164746.xyz",
        "url": "https://ip.164746.xyz",
    },
    {
        "name": "微测网 monitor.gacjie.cn",
        "url": "https://monitor.gacjie.cn/page/cloudflare/ipv4.html",
    },
]

OUTPUT_FILE = Path(__file__).resolve().parent / "ip.txt"
MIN_TOTAL_IPS = 5  # 有效 IP 总数低于该值视为整体异常，保留旧文件并报错退出

IP_PATTERN = re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])")
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}


def is_valid_public_ipv4(ip: str) -> bool:
    try:
        addr = ipaddress.IPv4Address(ip)
    except ValueError:
        return False
    return addr.is_global and not addr.is_multicast


def build_session() -> requests.Session:
    retry = Retry(
        total=3,
        connect=3,
        read=2,
        backoff_factor=1,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=frozenset(["GET"]),
    )
    session = requests.Session()
    session.headers.update(HEADERS)
    session.mount("https://", HTTPAdapter(max_retries=retry))
    session.mount("http://", HTTPAdapter(max_retries=retry))
    return session


def extract_ips_from_html(html_bytes: bytes) -> list[str]:
    soup = BeautifulSoup(html_bytes, "html.parser")
    results = []
    seen = set()

    # 优先从表格行 <tr> 提取（各源站的优选 IP 均在表格行内）
    rows = soup.find_all("tr") or [soup]
    for row in rows:
        text = row.get_text(" ", strip=True)
        for match in IP_PATTERN.findall(text):
            if is_valid_public_ipv4(match) and match not in seen:
                seen.add(match)
                results.append(match)
    return results


def fetch_source(session: requests.Session, source: dict) -> list[str]:
    response = session.get(source["url"], timeout=(5, 15))
    response.raise_for_status()
    return extract_ips_from_html(response.content)


def write_step_summary(lines: list[str]) -> None:
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")


def main() -> int:
    session = build_session()
    merged_ips: list[str] = []
    merged_seen = set()
    report_rows: list[str] = []
    failed_sources: list[str] = []

    for source in SOURCES:
        label = source["name"]
        try:
            ips = fetch_source(session, source)
            if not ips:
                raise ValueError("页面请求成功，但未解析到有效 IPv4 地址")
        except Exception as exc:
            failed_sources.append(label)
            msg = f"{label} 抓取失败：{exc}"
            print(f"::warning::{msg}")
            print(f"[警告] {msg}")
            report_rows.append(f"| {label} | ❌ 失败（已跳过） | 0 | {source['url']} |")
            continue

        added = 0
        for ip in ips:
            if ip not in merged_seen:
                merged_seen.add(ip)
                merged_ips.append(ip)
                added += 1
        print(f"[成功] {label}: 解析到 {len(ips)} 个，新增去重后 {added} 个")
        report_rows.append(f"| {label} | ✅ 成功 | {len(ips)}（新增 {added}） | {source['url']} |")

    summary = [
        "## IP 抓取汇总",
        "",
        "| 源站 | 状态 | 解析 IP 数 | URL |",
        "| --- | --- | --- | --- |",
        *report_rows,
        "",
        f"合并去重后总计：**{len(merged_ips)}** 个 IP。",
    ]
    write_step_summary(summary)

    if len(merged_ips) < MIN_TOTAL_IPS:
        print(
            f"::error::有效 IP 总数仅 {len(merged_ips)} 个（低于阈值 {MIN_TOTAL_IPS}），"
            "判定为异常，保留原有 ip.txt 不做覆盖。"
        )
        return 1

    # 原子写入：先写临时文件再替换，避免中途异常破坏旧文件
    tmp_file = OUTPUT_FILE.with_suffix(".txt.tmp")
    tmp_file.write_text("\n".join(merged_ips) + "\n", encoding="utf-8")
    os.replace(tmp_file, OUTPUT_FILE)

    if failed_sources:
        print(f"⚠️ 部分源站未成功（{', '.join(failed_sources)}），已用其余可用源更新 {OUTPUT_FILE.name}，共 {len(merged_ips)} 个 IP。")
    else:
        print(f"✅ 所有源站抓取成功，已保存到 {OUTPUT_FILE.name}，共 {len(merged_ips)} 个 IP。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
