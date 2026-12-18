# 小红书千帆教辅组套上架 Skill

把一张 Excel 销售价格表和一组规格图整理成**按学段分组的商品上架清单**。小学、初中各规划一个链接，买家在同一链接里可以选单科，也可以选同年级、同学期的语数英三本套装。

适合需要核对书号、售价和规格图的出版社、电商运营与书店。**无需店铺账号就能跑通演示。** 公开版在本地处理文件，真实上架另需商家授权及可用的千帆客户端或已登录后台。

[输入格式与图片命名](references/input.md) · [给智能体的操作说明](SKILL.md) · [提交与开售核验](references/publish.md)

## 先看一个例子

假设一年级上册的英语单本在店里已经有链接。用随包示例跑一次预检，会得到下面四行。

| 同一小学商品下的选项 | 销售价 | 规格图 | 处理结果 |
|---|---:|---|---|
| 一年级上册 语文单本 | ¥10.00 | `语文11.png` | 保留 |
| 一年级上册 数学单本 | ¥10.40 | `数学11.png` | 保留 |
| 一年级上册 英语单本 | ¥9.20 | `英语11.png` | 已有链接，排除重复单本 |
| 一年级上册 语数英三本套装 | ¥22.20 | `套装11.png` | 保留为一个独立规格 |

英语仍是套装的一员。程序核对三本**定价**之和，套装**售价**直接取表中组合行的 22.20 元。缺少组合行时不会自行拼套或推算售价。

## 快速体验

在 GitHub 的 Releases 下载 `qianfan-book-bundles-v1.0.0.zip`，解压并进入包含 `SKILL.md` 的目录。需要 Python 3.10 或更高版本。以下命令适用于 macOS 和 Linux。

### 1. 安装依赖

```bash
python3 -m venv "$HOME/.venvs/qianfan-book-bundles"
source "$HOME/.venvs/qianfan-book-bundles/bin/activate"
python -m pip install -r requirements.txt
```

### 2. 生成示例并预检

```bash
work="$(mktemp -d)"
python scripts/demo.py "$work/sample"
python scripts/plan.py --book "$work/sample/books.xlsx" --images "$work/sample/images" \
  --shop demo-shop --series 示例卷 --stock 300 --mode mixed \
  --catalog "$work/sample/catalog.json" --out "$work/preview"
echo "$work/preview/review.csv"
```

演示使用虚构的价格表、测试色卡和店铺快照，所有输出都在临时目录。预期结果为**小学 3 个规格、初中 4 个规格、排除 1 行**，`preview_only` 为 `true`。

- 用 Excel 打开最后一行打印的 `review.csv`，按原表行号检查售价、库存、图片、排除原因和已知商品 ID。CSV 中售价的单位是元。
- 同目录的 `plan.json` 供程序继续处理，包含每个规格的 ISBN、以分为单位的售价、图片摘要和计划指纹。
- 如需验证安装，在仓库根目录运行 `python -m unittest discover -s tests`。

## 在 Codex 中使用

完成依赖安装后，在解压目录运行以下命令。目标目录已存在时请先比较版本，保留自己的修改。

```bash
dest="${CODEX_HOME:-$HOME/.codex}/skills/qianfan-book-bundles"
mkdir -p "$(dirname "$dest")"
mkdir "$dest" && cp -R SKILL.md requirements.txt agents references scripts "$dest/"
```

打开新对话，附上表格和图片目录路径。可以直接这样说。

> 请用 $qianfan-book-bundles 预检我提供的价格表和规格图，使用 ~/.venvs/qianfan-book-bundles/bin/python。小学到五年级，六年级起算初中。每个学段一个链接，保留单科和同年级同学期的语数英三本套装。按表中销售价格，每个规格库存 300。先给我看缺图、价格异常、疑似重复和各学段的规格清单。没有全店快照时注明未完成查重，不要写入店铺。

也可以直接用 Python 脚本。WorkBuddy、DeepSeek Harness 等环境可按照下方命令做本地预检，尚未验证这些智能体的端到端上架流程。

## 换成自己的书目

1. 每个工作表放一个系列，使用 `.xlsx`。前五列依次为 **类别、书号、书名、定价、销售价格**。套装单列一行，类别填“组合”，书名可填“一年级上册【语数英】”。多工作表用 `--sheet` 指定。
2. 图片放在同一目录。文件名按“科目或套装 + 年级数字 + 学期数字”命名。例如 `数学11.jpg` 是一年级上册数学，`套装62.png` 是六年级下册三本套装。使用边长 800 至 4096 像素、单张不超过 3 MiB 的正方形 JPEG 或 PNG。请人工核对封面文字。
3. 把下面的路径、店铺标识、系列名和库存替换成自己的值。系列名应出现在单本书名中。每次运行使用一个新的私有输出目录。

```bash
python scripts/plan.py --book "$HOME/books/价格表.xlsx" --images "$HOME/books/规格图" \
  --shop my-shop --series 同步练习 --stock 300 --mode mixed --primary-through 5 \
  --out "$HOME/books/预检-01"
```

| 想做什么 | 参数 |
|---|---|
| 单本、三本套装都可选 | `--mode mixed` |
| 仅单本或仅三本套装 | `--mode singles` 或 `--mode sets`。仅做套装也要保留三科明细行 |
| 小学读到五年级或六年级 | `--primary-through 5` 或 `--primary-through 6` |
| 对照已有商品查重 | 加上 `--catalog "$HOME/books/catalog.json"`，按[快照规范](references/input.md)准备全店数据 |

**未提供快照时只能预览，店内是否重复仍待核实。** 300 是示例中每个规格的库存份数。一套消耗三册，单本与套装共用实物库存时须另行核对备货。限价、包销、暂缓销售等标记会触发排除，仍需人工核实渠道限制。

## 从计划到真实上架

| 步骤 | 谁来做 |
|---|---|
| 核对书号、分组、核价、检查图片、对照快照查重 | `scripts/plan.py` |
| 核实店铺、类目规则、素材及物流，重新查重 | 商家或其授权的智能体，通过官方客户端或千帆后台 |
| 根据已核实资料准备未签名的商品请求 | `scripts/compose.py` |
| 登记操作，检查计划、请求与逐规格回读是否一致 | `scripts/guard.py`，使用同一份私有 SQLite 记录 |
| 上传素材、提交、查询审核、开售、获取真实回读 | 商家授权的外部执行环境，详见[提交与回读](references/publish.md) |

仓库里的脚本不会登录、签名或向千帆发送请求。创建回执只能证明提交结果。只有全部规格可售且售卖中列表命中原商品，才确认全部开售。超时或部分成功时，先核对原操作，避免重复提交。

请将真实表格、商品照片、店铺快照、凭据、Cookie、回执和数据库保存在仓库之外。本项目为独立工具，与平台无隶属关系。当前版本未附开源许可证。
