# 诉讼证据整理 · litigation-evidence-organization

面向中国大陆民事、刑事和行政案件的中文 Agent Skill。可以从混合材料开始整理，也可以从已有材料库直接制作证据清单或证据册。

## XTLaw 安装

插件 v1.0.1 支持 XTLaw 0.7.2 及以上的 0.x 版本。可在插件市场搜索「诉讼证据整理」，也可从 [Releases](https://github.com/QAyong/litigation-evidence-organization/releases) 下载 `.lexora-extension` 文件并在本地导入。启用后直接在对话中描述任务。安装包包含技能、参考文档和脚本，Python 和下方列出的可选依赖需单独准备。

## 通用安装与使用方法

```bash
git clone https://github.com/QAyong/litigation-evidence-organization.git
cd litigation-evidence-organization
```

在支持 Agent Skills 的客户端中导入含 [SKILL.md](SKILL.md) 的整个目录，保留 `references/` 和 `scripts/`。按客户端说明启用本地脚本执行权限。建议使用 Python 3.10 或更高版本。编册和截图排版还需在运行脚本的 Python 环境中安装依赖。

```bash
python -m pip install PyMuPDF Pillow
```

可以这样向助手提出请求：

> 先把指定文件夹里的材料按内容整理，保留原件和重复版本，列出需要人工复核的页。

> 根据起诉状，从原告角度按待证事实分组，把相互矛盾的记载和缺失凭证单独列给我核对。

> 按已确认的分组生成双版证据清单和证据册，每份独立材料从正面起印。

## 各阶段的输出

| 阶段 | 输出 | 说明 |
| --- | --- | --- |
| [材料整理](SKILL.md) | 原件副本、分类材料、卡片及总索引 | 使用 SHA-256 核验复制前后的文件内容 |
| [证据组织](references/evidence-grouping.md) | 内部证据分组方案 | 按诉讼角色和待证事实整理，保留冲突及缺口 |
| [证据清单](references/evidence-list.md) | 传统表格版和书记员非表格版 Markdown | 附 [Word 排版与打印说明](references/word-print-guide.md) |
| [证据册](references/bundle.md) | 电子版和双面打印版 PDF | 两级书签、连续正文页码、自动回填清单页码 |

可选功能包括[截图并排和长图分页](references/image-layout.md)、[录音文字稿格式](references/transcript-format.md)及[数据核验与对账方法](references/data-verification.md)。录音转写工具由使用者自行配置。

## 使用边界

- 图片识读和法律检索取决于客户端能力。法源未核实时仅按事实暂分，证明责任待核。
- 将案卷和生成结果保存在仓库外。使用云端模型或服务前，确认相关材料的保密要求与授权范围。
- 文件哈希核验只说明副本与源文件的字节是否一致。提交前请人工核对材料完整性、证据内容、法源、页码及实际提交范围。

## 构建与发布 XTLaw 包

在仓库根目录运行 `python3 xtlaw/build.py v1.0.1`，产物位于 `dist/`。发布新版时更新 `xtlaw/extension.json` 的版本号，保留插件和技能 ID。新增配套文件时同步更新 `xtlaw/build.py` 中的文件清单。推送与版本对应的 `vX.Y.Z` 标签后，GitHub Actions 构建安装包并创建正式 Release。市场检查新版本后发起审核 PR，审核合并后用户可在市场更新。

## 许可证

本项目源码和文档采用 [Apache License 2.0](LICENSE)。第三方依赖适用各自的许可证，分发或集成时请另行核对 [PyMuPDF](https://github.com/pymupdf/PyMuPDF#license-and-copyright) 的 AGPL 或商业许可条件。
