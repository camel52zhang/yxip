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


def main() -> int:
    account_id = os.environ.get("CF_ACCOUNT_ID", "").strip()
    namespace_id = os.environ.get("CF_KV_NAMESPACE_ID", "").strip()
    api_token = os.environ.get("CF_API_TOKEN", "").strip()
    # 容错处理：剥掉误粘贴的首尾引号及 "Bearer " 前缀
    api_token = api_token.strip("'\"").strip()
    if api_token.lower().startswith("bearer "):
        api_token = api_token[7:].strip()

    if not (account_id and namespace_id and api_token):
        print("ℹ️ 未配置 CF_ACCOUNT_ID / CF_KV_NAMESPACE_ID / CF_API_TOKEN，跳过同步到 BPB KV（不影响 ip.txt 更新）。")
        return 0

    ips = [line.strip() for line in IP_FILE.read_text(encoding="utf-8").splitlines() if line.strip()]
    if not ips:
        print("❌ ip.txt 为空，拒绝同步到 BPB，避免清空 Clean IPs。")
        return 1

    base_url = f"https://api.cloudflare.com/client/v4/accounts/{account_id}/storage/kv/namespaces/{namespace_id}/values/{KV_KEY}"
    session = requests.Session()
    session.headers.update({"Authorization": f"Bearer {api_token}"})

    import hashlib
    fp = hashlib.sha256(api_token.encode("utf-8")).hexdigest()[:10]
    id_hex = lambda s: len(s) == 32 and all(c in "0123456789abcdefABCDEF" for c in s)
    print(f"🔍 参数自检：Token 长度={len(api_token)}（SHA256 指纹前10位={fp}）；"
          f"CF_ACCOUNT_ID 是32位十六进制={id_hex(account_id)}（当前长度={len(account_id)}）；"
          f"CF_KV_NAMESPACE_ID 是32位十六进制={id_hex(namespace_id)}（当前长度={len(namespace_id)}）")

    # 1. 读取现有配置
    resp = session.get(base_url, timeout=(5, 20))
    if resp.status_code == 404:
        print(f"❌ KV 中找不到键 {KV_KEY}，请确认 CF_KV_NAMESPACE_ID 正确，并先登录一次 BPB 面板点击 Apply Settings 初始化配置。")
        return 1
    if not resp.ok:
        print(f"❌ 读取 BPB KV 失败：HTTP {resp.status_code} {resp.text[:300]}")
        if resp.status_code in (401, 403):
            # 用当前运行环境里的 Token 调 verify 接口，定位是 Token 本身无效还是 Account ID/权限不匹配
            v = session.get("https://api.cloudflare.com/client/v4/user/tokens/verify", timeout=(5, 20))
            print(f"🔍 当前 GitHub Secret 中的 Token 调 verify 接口结果：HTTP {v.status_code} {v.text[:300]}")
            if v.ok and v.json().get("success"):
                print("🧭 诊断结论：Token 本身在 GitHub 中有效！报 401/403 是因为【CF_ACCOUNT_ID 填错】（注意必须是 Account ID，不是 Zone ID / KV ID）或【Token 的 Account Resources 没包含该账户】。")
            else:
                print("🧭 诊断结论：GitHub Secret CF_API_TOKEN 里保存的字符串本身不是有效的 API Token（与本地测通的 Token 不一致，可能没保存成功或复制了别的内容）。")
        return 1

    try:
        settings = json.loads(resp.text)
        if not isinstance(settings, dict):
            raise ValueError("proxySettings 内容不是 JSON 对象")
    except ValueError as exc:
        print(f"❌ 解析 proxySettings JSON 失败：{exc}")
        return 1

    old_ips = settings.get("cleanIPs", [])
    settings["cleanIPs"] = ips

    # 2. 写回 KV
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
