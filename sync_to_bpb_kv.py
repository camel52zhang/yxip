"""将 ip.txt 中的优选 IP 自动同步到 BPB Panel 的 Clean IPs（直接更新 Cloudflare KV 中的 proxySettings）。

只修改 proxySettings JSON 里的 cleanIPs 字段，其余面板设置原样保留。
需在环境变量（推荐通过 GitHub Secrets 注入）中配置：
  - CF_ACCOUNT_ID: Cloudflare 账户 ID
  - CF_KV_NAMESPACE_ID: 绑定给 BPB（变量名为 kv）的 KV 命名空间 ID
  - CF_API_TOKEN: 具有 Workers KV Storage 读写权限的 API Token
"""

import json
import os
import sys
from pathlib import Path

import requests

IP_FILE = Path(__file__).resolve().parent / "ip.txt"
KV_KEY = "proxySettings"
API_BASE = "https://api.cloudflare.com/client/v4"


def sanitize_token(raw: str) -> str:
    token = raw.strip().strip("'\"").strip()
    if token.lower().startswith("bearer "):
        token = token[7:].strip()
    return token


def get_namespaces(session: requests.Session, account_id: str):
    """返回 (是否可访问, namespaces 列表)"""
    r = session.get(
        f"{API_BASE}/accounts/{account_id}/storage/kv/namespaces",
        params={"per_page": 100},
        timeout=(5, 20),
    )
    if not r.ok:
        print(f"      GET namespaces 失败详情：HTTP {r.status_code} {r.text[:250]}")
        return False, []
    try:
        data = r.json().get("result") or []
        return True, data if isinstance(data, list) else []
    except ValueError:
        return False, []


def main() -> int:
    account_id = os.environ.get("CF_ACCOUNT_ID", "").strip()
    namespace_id = os.environ.get("CF_KV_NAMESPACE_ID", "").strip()
    api_token = sanitize_token(os.environ.get("CF_API_TOKEN", ""))

    if not (account_id and namespace_id and api_token):
        print("ℹ️ 未配置 CF_ACCOUNT_ID / CF_KV_NAMESPACE_ID / CF_API_TOKEN，跳过同步到 BPB KV（不影响 ip.txt 更新）。")
        return 0

    ips = [line.strip() for line in IP_FILE.read_text(encoding="utf-8").splitlines() if line.strip()]
    if not ips:
        print("❌ ip.txt 为空，拒绝同步到 BPB，避免清空 Clean IPs。")
        return 1

    session = requests.Session()
    session.headers.update({"Authorization": f"Bearer {api_token}"})

    # 1. 验证 Token 有效性
    v = session.get(f"{API_BASE}/user/tokens/verify", timeout=(5, 20))
    v_ok = v.ok and v.json().get("success")
    print(f"🔍 Token verify 结果：active={v_ok}")
    if not v_ok:
        print("❌ Token 在 GitHub 中验证无效，请检查 CF_API_TOKEN Secret 是否为 API Token（非 Global API Key）。")
        return 1

    # 2. 收集候选账户（优先用 Secret 里的，再补充 Token 能看到的其他账户）
    candidate_accounts = [account_id]
    try:
        acc_resp = session.get(f"{API_BASE}/accounts", params={"per_page": 50}, timeout=(5, 20))
        print(f"   GET /accounts 返回：HTTP {acc_resp.status_code} {acc_resp.text[:250]}")
        if acc_resp.ok:
            for a in (acc_resp.json().get("result") or []):
                aid = a.get("id")
                aname = a.get("name")
                if aid and aid not in candidate_accounts:
                    candidate_accounts.append(aid)
    except Exception as e:
        print(f"ℹ️ 列出账户接口不可用（不影响按已知账户继续尝试）：{e}")

    # 3. 在候选账户中寻找包含目标 namespace_id 的可访问账户
    matched_account = None
    other_namespaces = []  # (account_id, title, ns_id)
    seen_accounts = set()

    for acc in candidate_accounts:
        if acc in seen_accounts:
            continue
        seen_accounts.add(acc)
        ok, namespaces = get_namespaces(session, acc)
        print(f"   检查账户 {acc} 的 KV 列表：可访问={ok}，命名空间数量={len(namespaces)}")
        if not ok:
            continue
        ns_ids = [ns.get("id") for ns in namespaces]
        if namespace_id in ns_ids:
            matched_account = acc
            break
        for ns in namespaces:
            other_namespaces.append((acc, ns.get("title", "?"), ns.get("id", "?")))

    if not matched_account:
        print("❌ 在所有可访问的 Cloudflare 账户下，都找不到 CF_KV_NAMESPACE_ID 对应的 KV 命名空间。")
        if other_namespaces:
            print("以下是当前 Token 能看到的全部 KV 命名空间（title / id），请核对 BPB 绑定的是哪一个：")
            for acc, title, nid in other_namespaces:
                print(f"   - 账户 {acc} | 名称: {title} | ID: {nid}")
        else:
            print("当前 Token 看不到任何 KV 命名空间列表（可能是 Token 的 Account Resources 范围未包含该账户）。")
        return 1

    if matched_account != account_id:
        print(f"🧭 发现 CF_ACCOUNT_ID 填错了！命名空间实际属于账户：{matched_account}（建议把 GitHub Secret CF_ACCOUNT_ID 更新为这个值）。")

    base_url = f"{API_BASE}/accounts/{matched_account}/storage/kv/namespaces/{namespace_id}/values/{KV_KEY}"

    # 4. 读取 proxySettings
    resp = session.get(base_url, timeout=(5, 20))
    if resp.status_code == 404:
        print(f"❌ KV 中找不到键 {KV_KEY}，命名空间 ID 匹配但不像已初始化的 BPB 配置，请先登录 BPB 面板点一次 Apply Settings。")
        return 1
    if not resp.ok:
        print(f"❌ 读取 BPB KV 失败：HTTP {resp.status_code} {resp.text[:300]}")
        return 1

    try:
        settings = json.loads(resp.text)
        if not isinstance(settings, dict):
            raise ValueError("proxySettings 内容不是 JSON 对象")
    except ValueError as exc:
        print(f"❌ 解析 proxySettings JSON 失败（该 KV 可能不是 BPB 面板使用的命名空间）：{exc}")
        return 1

    if "cleanIPs" not in settings and "panelVersion" not in settings:
        print("❌ 该 KV 中的 proxySettings 不包含 cleanIPs/panelVersion 字段，为避免写坏其他项目数据，已中止写入。")
        return 1

    old_ips = settings.get("cleanIPs", [])
    settings["cleanIPs"] = ips

    # 5. 写回 KV
    put_resp = session.put(
        base_url,
        data=json.dumps(settings, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json; charset=utf-8"},
        timeout=(5, 20),
    )
    if not put_resp.ok:
        print(f"❌ 写入 BPB KV 失败：HTTP {put_resp.status_code} {put_resp.text[:300]}")
        return 1

    try:
        body = put_resp.json()
        if isinstance(body, dict) and body.get("success") is False:
            print(f"❌ Cloudflare 返回失败：{body}")
            return 1
    except ValueError:
        pass

    print(f"✅ 已自动同步到 BPB 面板 Clean IPs：原 {len(old_ips)} 个 → 现 {len(ips)} 个。刷新 BPB 订阅链接即可生效。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
