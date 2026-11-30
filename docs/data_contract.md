# V0.2 数据约定

## 统一气象格式

每行对应一个UTC有效时间、位置和距地高度。`time, latitude, longitude, height_m`联合唯一。当前仅支持每个有效时间保留一个预报起报版本，正式回测应先按固定提前量选取档案。

| 字段 | 单位 / 含义 |
|---|---|
| time | ISO8601有效时间，UTC；无时区输入按UTC解释 |
| latitude / longitude | WGS84纬度/经度，度 |
| height_m | 风场距地高度m |
| wind_speed | m/s |
| wind_direction | 气象来向，北0°，顺时针 |
| gust | m/s；接口另存gust_height_m=10 |
| rain | mm/h，小时总量用于小时平均强度 |
| visibility | m |
| temperature / humidity | °C / %；接口为2m变量 |
| source | 明确标识预报、独立参考、合成数据 |
| issued_at | 原始预报起报时间；真实回测必填，不能用下载时间替代 |
| retrieved_at | 下载时间，只用于追溯 |
| height_method | native或vector_interpolation_10_80 / vector_interpolation_80_120 |

验证拒绝空表、缺失值、非有限数值、重复时空键和不合法值域。原始天气不自动填补。滞后特征仅使用相同空间高度下的连续历史小时，且检查其起报时间不晚于当前决策；模型对缺失滞后以零填补。

## 训练配对

`scripts.build_dataset`按统一时空键合并独立参考数据，新增：
`wind_speed_reference, gust_reference, rain_reference, visibility_reference, wind_direction_reference`，保留`source_reference`。

不同来源名字并不能自动证明独立性，仍需核验数据生产过程、变量高度及聚合口径。历史预报不能再被当作自己的观测标签。ERA5与气象站适配尚未实现。

训练按唯一有效时间70%/15%/15%划分；同一有效时刻的所有位置保持在同一分区。有issued_at时，训练样本的有效时间须早于验证分区最早起报时刻，残差校准样本须早于测试最早起报时刻。删去边界样本后需满足最低样本量。

残差JSON包含变量、校正方法、校准起止时间、整行经验残差和来源。仅验证分区参与残差校准，Test数据不参与。

## 空间CSV回测

额外必填：`row, col, source`；预报必填`issued_at`。可选`blocked`取0/1。

- 网格尺寸来自`config/benchmark.yaml`，默认21×21，格距500m，网格中心跨度10km。
- 原点经纬度来自`config/config.yaml`中的demo区域设置，行向北、列向东。
- 每个time/height必须有完整网格；经纬度须与行列网格位置一致。
- 预报和参考的有效时间/高度集合必须完整匹配，来源不能重合。
- 每个预报快照必须有唯一起报时间，校准截止时间及模型训练截止时间须严格早于它。
- CSV入口运行配置中的三条路线；合成入口通过mvp/extended选择一条或三条。
- 多源融合数据应先完成对齐并保留可追溯来源，不能把多源不一致字段直接混入同一快照。

真实CSV流程接收观测或再分析网格；本项目不会自动把单点预报扩散为虚构的真实城市天气场。

## 输出

GeoJSON为经度、纬度顺序，带point risk、mean、std、probability、low、high。UI导出另带不确定性来源。

航线JSON节点为行、列，Direct可以是连续小数节点；其余为整数网格节点。概率指风险模型超阈值频率，不是事故概率。

Benchmark清单记录来源、样本数、参数、环境和种子；CSV入口还记录输入文件SHA256。结果中的空值代表不可行或无可比较基线，不能填0作为收益。
# REAL 数据契约补充（V0.3）

- 统一配置：`config/validation_mvp.yaml`；配对产物：`data/processed/paired/real_weather_pairs.parquet`。
- Forecast 定义：Open-Meteo Previous Runs `best_match` 在有效时刻前固定 24 h 所对应的历史预报值。`forecast_initialization_time` 为空，状态为 `unavailable_by_provider`；`information_time = valid_time - 24 h`。不得把 information time 改称模式真实起报时刻。
- Reference 定义：ERA5-Seamless 再分析风、阵风、降水、温湿度，加 ZSHC METAR 精确 UTC 整点能见度。ERA5 是再分析，不是 observed UAV weather；METAR 仅是地面单站观测。
- 单位：UTC、m/s、风向为从正北顺时针的来向、mm/h、m、°C、%。
- 配对键：`point_id + valid time + height_m`，一对一校验；不进行最近时间戳 merge。经纬度使用同一请求点，同时保留 forecast/reference 返回网格中心和两者距离。
- 高度：80 m 由 10/100 m 风矢量插值；Forecast 120 m 由 100/200 m 插值；ERA5 Reference 120 m 由 10/100 m 明确外推；60 m 由 10/80 m 插值；100 m 由 80/120 m 插值。所有行保留 `source_variable`、`source_height`、`interpolation_method`、`derived_flag`。
- gust 在所有飞行高度仍来自 10 m，保留 `gust_source_height_m=10`，不得称为 60/80/100/120 m 实测阵风。
- Previous Runs 不提供历史能见度。Forecast `visibility=10000 m` 是显式 assumed value；Reference METAR visibility 绝不进入规划端。
- 数据类别必须使用以下标签：`synthetic`、`real forecast`、`reference/reanalysis`、`observed METAR`、`assumed UAV parameters`、`measured/calibrated UAV parameters`。当前不存在最后一类数据。

# V0.4 静态空间特征与局地化契约

- 静态网格键为 `row + col`，必须包含 `latitude, longitude, elevation_m, slope_north, slope_east, slope_magnitude, building_density, mean_building_height_m, building_height_known_fraction, landcover_class, roughness_length_m`。
- DEM 来自缓存的 AWS Terrain Tiles / Terrarium；OSM 建筑与地表原始 JSON 永久保留并记录 SHA-256。
- `building_density` 是基于 OSM 建筑中心和占地代理的面积密度估计。缺少轮廓时使用 150 m² 默认占地，缺少高度时使用 12 m 默认高度；不得描述为实测建筑密度或实测建筑高度。
- `localization_metadata.independent_local_truth=false` 必须保留。局地化 Forecast 是规划输入；局地化 Reference 只评价已冻结路线。二者共享静态模型，不能声称 Reference 是独立高分辨率局地真值。
- 变量级校正映射仅由 Validation MAE 决定；当前为 Wind→Raw、Gust→Temporal LightGBM、Rain→Raw。Test 标签不得更改映射、residual、局地化参数或 planner 权重。
- 汇总 315,360 行时必须写明“9 个空间点×8,760 小时×4 高度的时空记录”，不得暗示为同数量的 IID 样本。置信区间按日期或气象事件分块，不进行 row-level bootstrap。
