# yxip 优选 IP 自动抓取

每 **3 小时**自动抓取多个 Cloudflare 优选 IP 源站，合并、校验并去重后生成 `ip.txt`（每行一个 IPv4 地址）。

## 抓取频率

- 定时规则：`17 */3 * * *`（UTC 每 3 小时的第 17 分钟执行，每天 8 次，错开 GitHub 整点调度高峰）。
- 对应北京时间约为：`08:17`、`11:17`、`14:17`、`17:17`、`20:17`、`23:17`、`02:17`、`05:17`（GitHub 定时任务可能存在数分钟排队延迟）。
- 同时支持在 GitHub Actions 页面手动触发（`workflow_dispatch`）以及向 `main` 推送代码触发。

## 数据源

| 源站 | 地址 | 说明 |
| --- | --- | --- |
| 微测网 wetest.vip | https://www.wetest.vip/page/cloudflare/address_v4.html | 移动 / 联通 / 电信线路各 5 个优选 IP（主源，数据实时更新） |
| ip.164746.xyz | https://ip.164746.xyz | 通用优选 IP 列表 |
| 微测网 monitor.gacjie.cn | https://monitor.gacjie.cn/page/cloudflare/ipv4.html | 备选源；若被海外网络/WAF 拦截会自动降级跳过并给出告警 |

## 数据保护机制

- 使用标准库 `ipaddress` 校验公网 IPv4 合法性，并全局去重。
- 单个源站失败时只输出 `::warning::` 警告，自动用其余成功源站的结果更新。
- **不会提前删除旧文件**：只有在内存中汇总结果且有效 IP 总数 ≥ 5 时，才原子替换写入 `ip.txt`；否则报错退出（CI 显示失败），完整保留上一份 `ip.txt`。
- 每次运行的各源站抓取明细会写入 Actions 运行页的 **Summary** 面板。

## 自动同步到 BPB Panel（Clean IPs）

仓库内置 `sync_to_bpb_kv.py`，每次抓取完成后可自动把 `ip.txt` 写入 BPB Panel 的 `Clean IPs`，无需手动复制粘贴。

- **原理**：BPB Panel 将设置保存在 Cloudflare KV 的 `proxySettings` 键（JSON）中，其中 `cleanIPs` 字段为字符串数组。脚本只替换 `cleanIPs` 字段并保留其他所有设置（`panelVersion`、`ports`、DNS 等），不会改动订阅链接。
- **执行顺序**：先提交并推送 `ip.txt` 到仓库，再执行 BPB 同步——即使 BPB 同步失败也不影响 `ip.txt` 的正常更新。
- **未配置 Secrets 时**：自动跳过并正常退出（退出码 0），CI 保持绿色。

### 配置方法

在仓库 `Settings → Secrets and variables → Actions` 中添加以下 3 个 Secret：

| Secret 名称 | 获取方式 |
| --- | --- |
| `CF_ACCOUNT_ID` | Cloudflare 后台 URL 中的第一段 32 位 ID：`https://dash.cloudflare.com/<Account_ID>/...` |
| `CF_KV_NAMESPACE_ID` | BPB 项目 `设置 → 绑定` 中变量名为 `kv` 所指向的 KV 命名空间 ID（也可从 `存储和数据库 → Workers KV` 点进命名空间后的 URL 复制） |
| `CF_API_TOKEN` | `https://dash.cloudflare.com/profile/api-tokens` 新建**自定义令牌**：选「从 Account 策略开始」→ 范围 `包括 → 所有账户`（或指定账户）→ 权限搜索 `Workers KV` 勾选 **`编辑`**；过期时间选「无过期时间」，客户端 IP 过滤留空 |

> ⚠️ 注意：
> - 必须使用 **API Token**，不能填 Global API Key，也不能把只含 `Zone / DNS` 权限的域名解析 Token 拿来用。Cloudflare 对「Token 有效但无账户资源权限」同样返回 `401 code 10000 Authentication error`（而不是 403）。
> - 若 `CF_ACCOUNT_ID` 填错，脚本会自动遍历 Token 可见的账户并定位包含目标 KV 命名空间的正确账户；仍失败时会打印自检诊断信息。
> - 同步完成后，在代理客户端（v2rayN、Shadowrocket 等）中**更新订阅链接**即可获取最新节点地址。按 BPB 官方说明，Clean IPs 对 Normal（普通）订阅效果最明显。

## 本地运行

```bash
pip install -r requirements.txt
python collect_ips.py
# 如需本地测试 BPB 同步，先设置 CF_ACCOUNT_ID / CF_KV_NAMESPACE_ID / CF_API_TOKEN 环境变量：
python sync_to_bpb_kv.py
```

## 相关参考站点

- https://cf.090227.xyz
- https://stock.hostmonit.com/CloudFlareYes
