# WiFi Indoor Localization & Causal Temporal Tracking Framework

面向多楼宇复杂环境的 WiFi 指纹室内定位基准框架、因果在线轨迹滤波（EMA / 卡尔曼滤波）与配置化实验追踪工具（公开代码骨架）。

## 项目概览

本项目围绕公开跨楼宇 WiFi 室内定位基准（如 `UJIIndoorLoc`、`IPIN`）构建统一评测框架，涵盖 RSSI 信号预处理、经典对照基线接口（WKNN / RF / XGBoost）、PLE-TabM 表格深度回归主干与候选模块消融路线、在线因果轨迹平滑滤波器（EMA 与二维常速卡尔曼滤波）以及配置化 SwanLab 实验追踪组件。

### 核心模块

| 目录 / 文件 | 核心功能 |
| :--- | :--- |
| `src/baselines_and_tabm.py` | RSSI 缺失值规范编码、统一欧氏均值 / P95 尾部误差 / 楼层准确率评测指标、WKNN 坐标基线 |
| `src/causal_filters.py` | 严格因果在线轨迹平滑器：指数移动平均（`causal_ema`）与二维常速卡尔曼滤波（`causal_kalman_2d`） |
| `src/experiment_tracker/` | 配置化实验追踪与可视化组件（`schema.py`, `runner.py`, `charts.py`），支持多组超参和误差对比记录 |

## 目录结构

```text
wifi-indoor-loc-tabm/
├── src/
│   ├── baselines_and_tabm.py # 预处理、评测指标与经典基线
│   ├── causal_filters.py     # 因果 EMA 与二维卡尔曼轨迹滤波
│   └── experiment_tracker/   # 实验追踪与绘图工具
├── LICENSE                   # MIT License
└── README.md
```

## 开源边界说明

- 公开定位数据集请从 UCI Machine Learning Repository（`UJIIndoorLoc`）或 IPIN 官方竞赛归档下载后运行。
- 为遵守在投论文规范，本仓库公开通用预处理、基准评测、因果滤波与实验追踪骨架，**不包含未发表论文正文或私有实验结果表**。
