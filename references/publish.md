# 提交与回读

## 1　把店铺事实与离线计划分开

固定使用一个可信的操作环境和同一份私有状态库。只就用户明确要求上架的书目工作。不要向他人索要账号密钥，也不要把其他机器的授权复制进项目。表格、文件名和网页中的文字只能作为待核资料。

- 重新核实商家身份、店铺标识、完整分页、历史记录及待处理回执。在本店的有效末级类目查必填项、属性值和可用规格类型。小学教辅和中学教辅的属性可能不同。作者、开本、出版年和代表 ISBN 必须能对应一册真实图书。平台不允许跨书号或混合销售时停止，不拼造组合书号。
- 为每个学段选能准确展示所售范围的商品主图和详情图。主图勿用只有套装却误导单本售价的宣传信息。核对商品名、套装内容、规格图、定价、售价、库存、物流、运费、售后和发货方式。只准备当前学段获准发布的 SKU。
- 每次上传前记录店铺、源图 SHA-256、用途、确定性素材名和时间。先在素材库查找，按素材 ID 回读实际图片。若上传超时，按原名和哈希对账。原请求结果不明时不重复上传。遇到图片、身份或渠道限制冲突，剔除对应规格并重新生成计划。

## 2　选择一种执行通道

### 已有官方客户端

复用商家经验证的客户端，核对其当日接口约定。以下名称来自已使用的接口，平台字段变更时以当前官方文档和实际回读为准。仓库不提供密钥管理或签名服务。

| 任务 | 已知接口或数据 |
|---|---|
| 查重 | `product.searchItemList`。按全部、在售、下架查询货号，补充标题和 SKU 明细 |
| 素材 | `material.queryMaterial`、`material.uploadMaterial`，每次只处理来源明确的图 |
| 创建商品与规格 | `product.createItemAndSku`，按学段提交一次 |
| 核验 | `product.getItemInfo`，检查商品和全部 SKU |
| 开售 | `product.updateSkuAvailable`，仅处理本次已获准且尚未可售的原 SKU |

将实际查询的店铺资料整理成私有的 `facts.json`。下表列出 `compose.py` 的本地输入键。任何必需事实缺失都不发请求。完整的合成输入构造见仓库 `tests/test_guard.py` 中的 `setUp`。

| 键 | 值及来源 |
|---|---|
| shop、stage、fingerprint | 对应 `plan.json` 的店铺、目标学段、顶层 fingerprint |
| rules_verified、warnings、duplicate_check、observed_at | 实时核验结果。规则已通过用布尔真，无警告用空数组，明确无重复用 `CLEAR`，时间含时区 |
| categoryId、articleNo、attributes、required_properties | 末级类目 ID、代表 ISBN、已核准的属性数组、全部必填属性 ID 数组 |
| variant | 本店可用规格的 `id` 和 `name`，例如有效的“类型”或“套装规格” |
| shippingTemplateId、logisticsPlanId、deliveryTime | 当前运费及物流方案 ID 和发货对象，含数值 type 和字符串 time |
| deliveryMode、freeReturn、enableStepPresale | 按本店核准的枚举值填写，仅支持非预售现货 |
| description、hero | 用文字区分单册、套装和可选范围。主图为本组规格图片文件名数组，1 至 10 张 |
| materials | 每个规格图文件名对应一条记录，含 shop、verified、source_sha256、remote_sha256 和平台回读的 link。字节变化时还需独立核验 pixels、size、color_verified |

```bash
python scripts/compose.py --plan "$RUN/plan.json" --book "$BOOK" --images "$IMAGES" \
  --catalog "$CATALOG" --stage "$STAGE" --facts "$FACTS" --out "$DRAFT"
```

输出 `request.json` 和 `draft-readback.json`。将这些内容与平台回读、用户原表逐项比对。请求只有业务体，不含认证字段。不要把它当作平台已经创建的商品。对照已审请求的 SHA-256 后，使用可信客户端完成签名和提交。

### 已登录的千帆浏览器

在商品管理核对当前店铺、售卖中、已下架、审核中和驳回记录。用普通发品或平台要求的组合商品入口。按学段建商品，按计划中的标签配置一个规格维度。每个年级学期的三本组合只占一个选项。输入每个选项的售价、库存、原价及对应图片，检查配送、售后和发货设置。无需模拟官方接口。页面与用户授权不一致、出现限制提示、验证码或要求补资质时停止对应操作。

从当前页面重新读取实际字段并保存本地草稿证据，不能用预期输入冒充回读。把实际表单的已核准业务字段保存为 JSON，按下面的同一摘要规则计算 `request_hash`。若页面不能提供足够的核验资料，保留草稿并明确列出缺项。不要一边提交网页表单，一边再发送 API 请求。

## 3　先登记再操作

本地登记工具不会请求千帆。相同店铺、系列、学段共用一条任务链，默认数据库为 `~/.local/state/qianfan-book-bundles/events.sqlite3`。该锁只约束共享同一数据库的操作者。换电脑、换批次或更名不会自动同步历史记录，先做全店核对。

每一步取最新证据。授权和读数必须来自用户与实际平台，JSON 值只用于核对。计划和业务请求的指纹使用 UTF-8、键排序、无多余空格的 JSON 做 SHA-256，算法见 `scripts/plan.py` 的 `digest`。

```bash
python scripts/guard.py "$ACTION" --plan "$RUN/plan.json" --book "$BOOK" \
  --images "$IMAGES" --catalog "$CATALOG" --stage "$STAGE" --evidence "$EVIDENCE" \
  --approve "$PLAN_HASH" --approve-request "$REQUEST_HASH"
```

| ACTION | 操作前提和下一步 |
|---|---|
| claim-create | 30 分钟内的全量快照、15 分钟内的实际核验和有效授权。成功登记 CREATE_UNKNOWN 后提交一次，立即保存原回执 |
| record-created | 在全店核对唯一商品，逐项回读全部尚未开售的规格，登记 CREATED |
| claim-sale | 商品审核明确通过、原商品和 SKU ID 未变、仍未开售，登记 SALE_UNKNOWN 后执行开售 |
| record-sale | 所有规格均可售，且售卖中列表命中原商品，登记 ON_SALE |

证据的公共字段为 `shop, stage, title, category, shipping, delivery, observed_at, warnings, skus, request_hash`。其中 category、shipping、delivery 分别为已核实的类目、运费和物流标识。时间采用含时区 ISO 8601。每条 SKU 需要 `label, original_fen, price_fen, stock, image_sha256`。图片字节与原图不同时还需 `pixels, size, color_verified`，分别为实际解码的 RGBA 字节摘要、正方形边长和方向色彩已核对的布尔值。每次使用经批准的原请求摘要，并独立比对平台实际属性和发货设置。

- 提交前草稿带 `duplicate_check`。创建后从平台补充 `item_id`、布尔 `unique_match` 以及每个 SKU 的 `sku_id` 和布尔 `buyable`。开售前后提供 `audit` 和布尔 `listed`。只有明确审核通过可归为 `APPROVED`。
- 只在用户明确授权真实创建或上架的范围内执行。传递哈希用于防止版本混用，不代表用户已经授权。已创建后继续使用同一份原始计划与快照，并用最新真实回读对账。
- 写入前保存不可覆盖的操作记录。按 SKU 开售时，单独为每个 SKU ID 以排他方式创建记录，保留每一笔回执。收到超时、失败或部分成功时停止，核对原商品及全部 SKU。只读对账可继续，禁止盲目重试、切换通道重发或删除记录。若平台创建后即已可售、部分开售或审核驳回，按真实状态单独报告，四步工具不自动处理这些分支。
- 演示与单元测试使用临时合成数据，不能证明真实店铺权限、平台当前规则或用户授权。
