# AIC算法主题赛智慧气象国二

作品：**智航云盾低空气象风险导航**

智航云盾面向园区巡检转场，提供气象查询、机型任务配置、航线规划、时间与高度优化、天气更新和结果导出。工程包含 React/Cesium 三维工作台、Streamlit 后台工作台和 FastAPI 任务服务。

## 参赛材料

[下载答辩 PPT、作品方案、海报、演示视频、使用说明和技术佐证](https://github.com/zq060628/AIC-Smart-Weather-Second-Prize/releases/tag/aic-2026)。

## 安装环境

使用 Windows、Python 3.11、Node.js 20.19 或更高兼容版本。工程目录中执行：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-runtime-lock.txt
cd web3d
npm ci
cd ..
```

## 启动项目

双击 `启动三维操作台.cmd` 启动三维工作台与 API，浏览器打开 `http://127.0.0.1:5174/`，API 地址为 `http://127.0.0.1:8001/`。

后台工作台使用以下命令启动：

```powershell
.\.venv\Scripts\python.exe -m streamlit run streamlit_app.py --server.address 127.0.0.1 --server.port 8517
```

浏览器打开 `http://127.0.0.1:8517/`。也可双击 `启动项目.cmd` 使用默认端口 8501 启动后台。

## 任务操作

1. 选择历史回放、实时预报或模拟天气模式。
2. 选择机型，设置起终点、起飞时间、固定高度、航时、电量及整程风险预算。
3. 选择气象图层，查看单位、色标与图层说明。
4. 生成任务航线，在结果面板查看候选路线、航程、航时和能耗。
5. 使用时间与高度优化选择候选方案；使用飞行回放观察沿途位置。
6. 天气或位置变化后检查剩余路线，查看保持、局部调整或全局替代的结果。
7. 导出任务报告、GeoJSON航线与任务数据。

## 后台功能

后台包含任务规划、气象任务工作台、航线对比、飞行窗口、风险解释、验证回测、任务方案优化、独立时段验证和零降水任务九个页面。历史资料与模型随工程提供；实时预报和在线底图通过网络加载。

## 工程结构

| 目录 | 内容 |
|---|---|
| api/ | 统一任务接口与服务适配 |
| app/ | 后台工作台及页面 |
| web3d/ | 三维界面、地图交互与前端资源 |
| src/ | 气象处理、机器学习、风险与路线计算 |
| config/ | 机型、任务、气象及空间配置 |
| data/ | 气象资料与地形数据 |
| outputs/ | 页面加载的模型与任务结果 |
| scripts/ | 数据获取、模型训练、任务分析及启动工具 |

## 气象与技术来源

- 历史预报与 ERA5-Seamless 再分析经由 Open-Meteo 获取，数据采用 CC BY 4.0。项目对数据进行了时空配对和部分高度插值。[Open-Meteo 数据使用条款](https://open-meteo.com/en/terms)
- 地面能见度来自 Iowa Environmental Mesonet 的 ZSHC METAR 档案。[IEM ASOS/AWOS/METAR 数据](https://mesonet.agron.iastate.edu/request/download.phtml)
- © OpenStreetMap contributors。建筑与地表原始数据和由其派生的相应数据按 ODbL 分发。[OpenStreetMap 版权与许可](https://www.openstreetmap.org/copyright)
- 高程来自 Mapzen Terrain Tiles，项目解码瓦片并计算地形特征。全球 GMTED2010 和 SRTM 地形数据由美国地质调查局提供。[地形瓦片署名与许可](https://github.com/tilezen/joerd/blob/master/docs/attribution.md)

系统使用 LightGBM、scikit-learn、FastAPI、React、Cesium 和 Streamlit。各第三方组件的许可证随相应依赖及资源提供。
