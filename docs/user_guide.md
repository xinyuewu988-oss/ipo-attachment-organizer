# 安装与使用

## 在 Codex 中安装

从 GitHub 下载项目 ZIP，解压后把整个目录放到项目的 `.agents/skills/ipo-attachment-organizer/`。目录内应直接包含 `SKILL.md`、`scripts/`、`src/` 和 `pyproject.toml`。如需个人使用，也可以放到用户目录的 `.agents/skills/` 下。Codex 通常会自动发现，未出现时可重启 Codex。

进入上述 Skill 目录，用 Python 3.12 或更新版本创建环境。Windows PowerShell 示例

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[test]"
```

macOS 或 Linux 使用 `python3 -m venv .venv`，随后执行 `.venv/bin/python -m pip install -e '.[test]'`。OCR 引擎需要另行安装。Tesseract 适用于跨平台使用，Windows OCR 桥接仍为实验功能。

## 扫描与匹配

在 Skill 目录运行下列命令，将示例路径换成项目根目录。默认只扫描并生成报告。

```powershell
.\.venv\Scripts\python.exe scripts\main.py "D:\IPO_Project" --ocr-backend none
```

如存在多个底稿目录，查看输出的候选目录，使用 `--working-papers-dir` 指定正确目录后重新运行。可用 `--output` 指定结果目录。输出可能含敏感资料，请保存在受控的本地位置。

可选的 `--semantic-model` 使用本机 `127.0.0.1:11434` 的 Ollama 服务。先自行安装 Ollama 和可信的本地模型，用 `ollama ls` 查看模型名。示例中的模型名需替换为已安装的名称。

```powershell
.\.venv\Scripts\python.exe scripts\main.py "D:\IPO_Project" --semantic-model "local-model"
```

该选项对规则无法确定的目标最多检查五个候选，引用必须出现在提供的文本片段中。需要辅助分类时再加 `--semantic-classification`。分类和匹配均需人工复核。服务不可用或输出无效时，报告记录错误并保留规则结果。不要将本地服务配置为云模型。模型和服务由使用者自行选择和管理。

## 审阅和复制

在结果目录打开 `Attachment_Review_Template.csv`，逐行填写 `approved`、`rejected`，未决定的留空。可填写 `output_folder` 和 `output_name`。先运行预览，检查 `Copy_Preview.csv`、`Completeness_Report.csv` 和 `Organization_Exceptions.csv`。

```powershell
.\.venv\Scripts\python.exe scripts\apply_review.py "D:\Results\Run_ID" "D:\Results\Run_ID\Attachment_Review_Template.csv"
```

确认预览后，在相同命令末尾加 `--apply` 执行复制。原文件保留不变。`Attachment_Index.csv` 记录原路径和已复制路径。重复执行时会核对已记录的副本，未通过核对的文件不会被覆盖。压缩包内部文件目前只能分析，不能直接复制整理。

## 自定义命名

可通过 `--naming-rules config/naming_rules.example.json` 指定项目命名规则。示例会按每份底稿的目标顺序建议编号，只有显式启用 `assign_sequence` 才会生成顺序号。请根据项目规则修改示例并审阅每行建议。支持 `paper_number`、`paper_name`、`attachment_number`、`attachment_name`、`sequence` 和 `extension`。缺少所需字段时保留空白建议。

## 常见输出

- `File_Inventory.xlsx` 和 `Exceptions.csv` 记录扫描结果及解析异常。
- `Working_Paper_Analysis.xlsx` 记录底稿字段与附件要求。
- `Attachment_Matching_Plan.xlsx` 和 `Matching_Exceptions.csv` 记录候选理由、缺少候选、歧义、重复及潜在版本冲突。
- `Attachment_Index.csv`、`Organization_Summary.json` 和 `operation_log.jsonl` 记录审阅和复制结果。
- `Database/project_index.sqlite` 保存本地索引，可用 `scripts/search.py` 检索。

匹配等级是启发式标签，文件存在也不代表尽调证据充分。无法解析的格式、OCR 错误和版本冲突均需人工核对。
