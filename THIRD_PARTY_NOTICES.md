# 第三方来源与许可边界

仓库根目录的 MIT License 适用于本项目自有源代码。它不替代下列上游许可，不授予第三方商标权，也不把下载得到的素材或模型改为本项目所有。

## PokéAPI 数据

图鉴构建脚本读取 [PokéAPI/pokeapi 固定快照](https://github.com/PokeAPI/pokeapi/tree/2bf639e5572812a67d2b94903fdcb9d095f5aeb2/data/v2/csv)。来源方为 Paul Hallett 和 PokéAPI contributors。

上游仓库的 [LICENSE.md](https://github.com/PokeAPI/pokeapi/blob/2bf639e5572812a67d2b94903fdcb9d095f5aeb2/LICENSE.md) 包含再分发时保留版权声明、许可条件和免责声明，以及不得未经许可借其名称背书的条件。重新分发下载的上游内容或由其形成的数据包时，应一并保留上游适用声明，不能仅附本项目 MIT License。

此仓库不附带原始 CSV 或已构建数据库。运行 `scripts/build_data.py` 会在本机下载并记录来源与文件哈希。涉及宝可梦名称、描述等内容的第三方权利，不因 PokéAPI 的代码许可或本项目开源而转移。

## 宝可梦图片、名称和商标

网页图片按需来自 [PokéAPI/sprites](https://github.com/PokeAPI/sprites) 的 `official-artwork` 路径。README 的图鉴、问答和组队截图包含界面中显示的缩略图。仓库不提供独立立绘文件或素材集，截图中的第三方形象和商标不适用本项目的 MIT 许可。创作工坊截图展示一次本机生成结果，未用作对照评测的输入。

上游 [LICENCE.txt](https://github.com/PokeAPI/sprites/blob/master/LICENCE.txt) 明确说明图像内容版权归 The Pokémon Company，同时说明仓库的 CC0 发布安排。该安排不能被概括为“所有宝可梦图像均由本项目按 MIT 授权”；第三方权利与商标仍需单独考虑。PokéAPI 的上述许可也明确提示 Pokémon 及其角色名称属于 Nintendo 的商标。

本项目不主张拥有这些图像、角色或商标，不表示获得相关权利人的商业授权或背书。

## 可选模型

| 模型 | 下载来源与许可 | 本项目处理方式 |
|---|---|---|
| `intfloat/multilingual-e5-small` | [官方模型卡](https://huggingface.co/intfloat/multilingual-e5-small)，模型卡标记为 MIT | 构建脚本固定模型版本，只有显式允许时才下载；不分发权重 |
| `stable-diffusion-v1-5/stable-diffusion-v1-5` | [模型卡](https://huggingface.co/stable-diffusion-v1-5/stable-diffusion-v1-5) 与 [CreativeML OpenRAIL-M 许可](https://huggingface.co/spaces/CompVis/stable-diffusion-license) | 仅提供下载、验证和调用代码；权重及其使用限制保持独立 |
| 用户导入的 LoRA | 由提供者的许可、基础模型条款及训练素材权利共同决定 | 仓库不提供权重；导入及校验功能不代表授予第三方内容权利 |

E5 脚本固定版本为 `614241f622f53c4eeff9890bdc4f31cfecc418b3`，SD1.5 脚本固定版本为 `451f4fe16113bff5a5d2269ed5ad43b0592e9a14`。实际下载与使用前应阅读对应模型发布者的完整条款；项目 MIT License 不消除模型的使用限制。

## 训练与评估资源

| 资源 | 固定来源 | 仓库内容 |
|---|---|---|
| 图文数据 | [reach-vb/pokemon-blip-captions](https://huggingface.co/datasets/reach-vb/pokemon-blip-captions/tree/3790f29981f74ca26bf11662048342e19c5b615e) | 提供校验、分组、划分和审核决定。图像和上游完整描述需另行获取 |
| 参考训练程序 | [Diffusers 官方训练示例](https://github.com/huggingface/diffusers/blob/0f252be0ed42006c125ef4429156cb13ae6c1d60/examples/text_to_image/train_text_to_image_lora.py) | 通过 [下载脚本](pokemon-lora/download_trainer.py) 获取并校验。上游程序遵循其 Apache-2.0 许可 |
| CLIP | [openai/clip-vit-base-patch32](https://huggingface.co/openai/clip-vit-base-patch32/tree/3d74acf9a28c67741b2f4f2ea7635f0aaf6f0268) | 仅提供文件校验清单、评估程序和实验数值 |

[Pokémon BLIP captions 数据卡](https://huggingface.co/datasets/reach-vb/pokemon-blip-captions/blob/3790f29981f74ca26bf11662048342e19c5b615e/README.md)列出的原作者为 Justin N. M. Pinkney（2022），原始图像来自 Few Shot Pokémon，描述由 BLIP 生成。引用版本来自 reach-vb 对 lambdalabs 数据集的镜像。[审核差异](pokemon-lora/configs/ai-review-delta.json)记录本项目改写的描述、排除决定与重复组信息。这份补充标注按 [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/) 单独提供，不适用根目录的 MIT 代码许可。

训练图文、模型及其衍生权重需按各自的上游条款使用。本仓库不附带数据库、图像集、模型权重或由第三方服务返回的原始对话。题目涉及的物种标识和属性事实取自上方注明的固定 PokéAPI 版本。

## 软件依赖

React、Vite、Lucide、FastAPI、Uvicorn、NumPy、scikit-learn、NetworkX、Pillow 及可选推理/检索依赖保留各自的版权和许可证。版本声明见 `frontend/package-lock.json`、`requirements.txt` 和各可选 requirements 文件；安装包内附带的许可证应予保留。

本仓库没有将依赖源码、`node_modules`、Python 虚拟环境或模型缓存打包为本项目自有内容。若自行打包发布构建产物，应根据实际包含的组件携带相应第三方许可声明。
