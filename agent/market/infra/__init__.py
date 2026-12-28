"""市集识别的**基础设施**：只依赖「一张图 + 一组格子」，不含业务名词。

| 模块 | 职责 | 关键入口 |
| --- | --- | --- |
| `layout.py` | 从截图**检测**商品框与行列（列周期自相关 + 价格框上沿锚定行） | `detect_layout` / `GridLayout` / `CellRect` |
| `price.py` | 按**颜色分界**在格内定位价格框（不用格高） | `find_price_bar` / `price_region` |
| `badge.py` | 徽标**模板匹配**（免费 / 20% / 50%）与币种蓝像素 | `find_badges` / `blue_pixels` |
| `text.py` | 从 OCR 结果里读出语义：限购、商品名、免费价格、**已售完** | `Token` / `resolve_name` / `SOLDOUT_MARK` |
| `frame.py` | 两帧是不是同一屏内容（滑动到底的判据） | `same_region` |
| `page.py` | 页面身份与残留购买面板 | `on_page` / `close_panel` |
| `click.py` | 由商品名框推出格子点击中心 | `locate_cell` |

**这一层不 import 上层的任何模块**，所以换市集、或者搬到别的任务时是整块拿走。

（原 `cell.py` 已删：它只是一份「格内条带比例」的说明表，没有任何代码引用，而唯一在用的
那条带子——逐格识别的文本带——定义在 `market/items.cell_text_roi` 里。留着一份不参与运行的
表，只会随几何调整而失同步。）
"""
