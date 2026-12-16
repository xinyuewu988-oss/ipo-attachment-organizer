# 开发环境

使用 Python 3.12 或更新版本。创建虚拟环境并安装项目及测试依赖，安装步骤见 [使用指南](user_guide.md)。

Windows PowerShell 中运行自动测试

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

macOS 或 Linux 使用 `.venv/bin/python -m pytest -q`。GitHub Actions 配置了 Windows 和 Ubuntu 测试。测试使用模拟文件，不需要真实 IPO 资料或模型服务。

本地 OCR 需要单独安装引擎及语言数据。可选的语义功能需要本机 Ollama 和已安装的本地模型。模型接口的自动测试使用模拟响应，真实模型效果需在受控环境中评估。

依赖许可元数据见 [依赖报告](dependency-licenses.md)。可用 `scripts/dependency_licenses.py` 根据当前环境重新生成报告。
