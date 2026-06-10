# Doubao Image Optimizer

基于火山引擎 Seedream 模型的图片优化工具。支持三种处理模式：

- **Enhance** — 图像增强（流程图/表格/文档，保留原始内容）
- **Generate** — AI 重绘（照片，Seedream 生成）
- **Custom** — 自定义 Prompt（你的提示词原样发送）

## 环境要求

- **Python 3.9+**
- 火山引擎 Ark 账号（获取 API Key 和 Endpoint）

## 快速启动

### Windows

双击 `start.bat`（自动创建虚拟环境、安装依赖、打开浏览器）

### macOS / Linux

```bash
chmod +x start.sh
./start.sh
```

启动后访问 `http://localhost:8080`

## 配置说明

| 配置项 | 说明 |
|--------|------|
| API Key | 从 Ark 控制台 → API Key 管理 获取 |
| Generation Endpoint | Seedream 推理接入点 ID（ep-xxx 格式） |
| Source Folder | 原图目录 |
| Output Folder | 生成结果保存目录 |

## 目录结构

```
├── app.py                 # 后端服务
├── doubao_client.py       # 豆包 API 客户端
├── image_processor.py     # 图像增强引擎
├── static/index.html      # 前端页面
├── start.bat              # Windows 启动脚本
├── start.sh               # macOS/Linux 启动脚本
├── requirements.txt       # Python 依赖
├── knowledge/             # 知识库文件（可选）
├── skills/                # 技能文件（可选）
└── config.json            # 配置文件（自动生成）
```
