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

## 本地运行

```bash
pip install -r requirements.txt
python collect_ips.py
```

## 相关参考站点

- https://cf.090227.xyz
- https://stock.hostmonit.com/CloudFlareYes
