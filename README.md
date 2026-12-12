# 砂 · Belmo 版

量汐的侦察兵，跑在 Belmo 免费档（0.5 vCPU / 512 MB / 不休眠）。

跟主脑那台砂不一样：**不带旧主脑、不接工蜂令牌、不碰帝国账本**。
它只做一件事——收一个 goal，用模型 + 三把工具跑完，把结果还回去。

## 接口

### `GET /health`
```json
{"ok":true,"who":"砂","model":"...","ready":true}
```

### `POST /run`
需要 `Authorization: Bearer $SHA_TOKEN`。

```bash
curl -X POST https://<app>.belmo.app/run \
  -H "Authorization: Bearer $SHA_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"goal":"抓取 https://example.com 并告诉我标题"}'
```

返回：
```json
{"ok":true,"answer":"...","steps":2,"elapsed_ms":6268,"trace":[...]}
```

## 工具（只有三个，全是只读）

| 工具 | 干什么 |
|---|---|
| `fetch` | 抓网页正文（去标签、压空白）。**拒绝内网地址** |
| `calc` | 四则运算，只认数字和 `+ - * / % ( )`，不 eval 任何名字 |
| `now` | 当前时间 |

## 环境变量

| 名 | 说明 |
|---|---|
| `SHA_TOKEN` | 调 `/run` 的令牌。**必填**，没它服务不认人 |
| `SHA_BASE_URL` | 模型通道，OpenAI 兼容，如 `https://.../v1` |
| `SHA_API_KEY` | 上面通道的钥匙 |
| `SHA_MODEL` | 模型名，默认 `deepseek-v4.1-flash-1017` |
| `SHA_MAX_STEPS` | 最多几步收敛，默认 6 |

## 边界

- 只读。不注册、不付款、不碰任何凭据、不执行上传或删除。
- 抓不到就说抓不到，不许猜、不许编。没法确认的写「未核实」。
- 公网服务，所以每个请求都要令牌。
