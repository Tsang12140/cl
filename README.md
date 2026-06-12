# A 股技术面选股雷达

这是一个 FastAPI 后端服务，用于按技术面规则筛选 A 股股票。

当前筛选条件：

- 多头排列：今日收盘价 > SMA20 且 SMA20 > SMA60
- 放量突破：今日成交量 > 过去 5 日均量 * 2
- 涨幅区间：3% < 今日涨幅 < 9.5%

## 环境准备

建议使用 Python 3.11 或 3.12。

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

如果 Windows 上执行 `python` 会打开 Microsoft Store 或报启动器错误，需要先安装官方 Python，或在“应用执行别名”里关闭 Python Store alias。

## 启动服务

```powershell
uvicorn main:app --reload --host 0.0.0.0 --port 8000
```

健康检查：

```powershell
curl http://127.0.0.1:8000/health
```

选股请求示例：

```powershell
curl -X POST http://127.0.0.1:8000/api/radar `
  -H "Content-Type: application/json" `
  -d "{\"codes\":[\"600519\",\"000001.SZ\",\"002594.SZ\"]}"
```

纯 6 位 A 股代码会自动补 yfinance 后缀，例如 `600519` -> `600519.SS`，`000001` -> `000001.SZ`。

## 运行测试

测试不依赖网络行情，主要验证代码规范化和技术指标筛选逻辑。

```powershell
python -m unittest
```

## 当前瓶颈

1. `yfinance` 是逐只股票实时拉取，批量扫全市场会慢，也可能遇到限流或数据缺失。
2. `ticker.info` 查询较慢，所以现在只在股票入选后再查询名称。
3. 当前项目只有 API，没有全市场股票池、任务调度、本地缓存和历史回测。

## 推荐突破路径

第一阶段先保证可运行和可测试：修复本机 Python 环境，跑通 `/health`、`/api/radar` 和 `python -m unittest`。

第二阶段引入行情缓存：把每日 OHLCV 保存到本地数据库或 Parquet 文件，API 扫描时优先读本地数据，避免每次请求都打外部行情源。

第三阶段扩展数据源：如果目标是 A 股全市场扫描，可以考虑 AkShare、Tushare 或自建日线数据同步任务；`yfinance` 更适合小批量验证，不适合稳定生产扫描。

## 上传到 GitHub

如果还没有本地 Git 仓库：

```powershell
git init
git add .
git commit -m "Initial stock radar backend"
```

然后在 GitHub 新建一个空仓库，不要勾选自动生成 README、`.gitignore` 或 license。复制仓库地址后执行：

```powershell
git branch -M main
git remote add origin https://github.com/<你的用户名>/<仓库名>.git
git push -u origin main
```

如果你已经有远程仓库：

```powershell
git remote add origin https://github.com/<你的用户名>/<仓库名>.git
git push -u origin main
```
