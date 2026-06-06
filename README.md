# OpenAI-compatible multimodal model tester

这个小工具用于验证你自己的 OpenAI-compatible 大模型 API，覆盖：

- 文生文：`text`
- 文生图：`image`
- 文生视频：`video`
- 图生图：`image-edit`

代码只使用 Python 标准库，不需要安装第三方包。

## Web UI

启动本地 Web 界面：

```bash
python3 web_ui.py --port 7861
```

然后打开：

```text
http://127.0.0.1:7861
```

Web UI 包含：

- 生成工作台：选择文生文、文生图、图生图、文生视频、图生视频、多图生视频模型
- 参数面板：根据 `ui_models.json` 里的 schema 自动生成输入框、下拉框和数字控件
- 图片输入：可选择 `input/` 目录图片，也可在页面上传图片到 `input/`
- 批量生成：同一组 prompt、输入图和参数可以一次提交多次，便于横向对比
- 参数预设：保存常用 prompt、输入图、URL 和参数组合
- 工作流模板：保存多步骤模型链路，例如图生图后继续图生视频；默认 adapter 为 `openai-compatible`
- 结果预览：文本、图片、视频会直接显示在页面里
- 视频进度：显示 task id、status、progress、等待时间和临时网络错误重试
- 模型管理：可视化管理厂商、API Base URL、API Key、模型分类、参数 schema，并支持一键验证
- 历史记录：查看可复现的生成记录、参数详情、结果预览，并把多条记录加入对比栏
- 资源管理：在页面删除 `input/` 或 `outputs/` 中不需要的文件

模型管理采用 schema 驱动。新增模型时，核心字段是：

```json
{
  "id": "my-new-model",
  "name": "My New Model",
  "capability": "image",
  "task": {
    "endpoint": "/images/generations",
    "model": "model-name",
    "payload": {}
  },
  "parameters": [
    {
      "name": "size",
      "label": "Size",
      "type": "select",
      "default": "1024x768",
      "options": ["1024x768", "1024x1024"],
      "target": "payload"
    }
  ]
}
```

`target` 支持：

- `payload`：写入请求体顶层参数
- `extra_body`：写入 `payload.extra_body`

Web UI 会在本地生成下面几个运行时文件，这些文件默认不会提交到 GitHub：

- `jobs.json`：任务状态持久化
- `generation_records.json`：生成历史记录
- `presets.json`：参数预设
- `workflows.json`：工作流模板

停止 Web 服务时，在启动服务的终端按 `Ctrl+C` 即可。

## 1. 配置

复制示例配置：

```bash
cp config.example.json config.json
```

设置 API Key：

```bash
export OPENAI_API_KEY="你的 API Key"
```

然后编辑 `config.json`：

- `base_url`：你的 API 基础地址，例如 `https://api.example.com/v1`
- `api_key`：可以保留 `${OPENAI_API_KEY}`
- `tasks.*.model`：分别填写文本、图片、视频、图生图模型名
- `tasks.*.endpoint`：如果你的服务端路径不同，在这里改
- `tasks.*.payload`：只保留模型支持的参数；如果报 `UnsupportedParamsError`，
  就把报错里提到的参数从对应任务的 `payload` 中删除

## 2. 运行

文生文：

```bash
python3 llm_tester.py text "用三句话介绍你的能力"
```

文生图：

```bash
python3 llm_tester.py image "一只透明玻璃材质的未来城市机器人，电影感光照"
```

文生视频：

```bash
python3 llm_tester.py video "镜头穿过未来城市街道，霓虹灯反射在雨水路面"
```

图片生成视频：

先把参考图片放到 `input/` 目录，比如：

```text
input/scene.png
```

然后运行：

```bash
python3 llm_tester.py video "让画面里的主体缓慢向前移动，镜头轻微推进" --input scene.png
```

多图生成视频时重复传 `--input`：

```bash
python3 llm_tester.py video "Create a smooth transformation scene between the two reference images, cinematic lighting, consistent character identity, natural motion" --input image1.png --input image2.png
```

图生图：

先把要修改的图片放到 `input/` 目录，比如：

```text
input/scene.png
```

然后运行：

```bash
python3 llm_tester.py image-edit "把这张图改成赛博朋克风格" --input scene.png
```

所有结果会保存到 `outputs/`，包括：

- 原始 JSON 响应：便于检查接口返回结构
- 文本结果：`.txt`
- 图片结果：`.png`
- 视频结果：`.mp4`

视频生成通常是异步任务，命令运行时会持续显示类似下面的进度：

```text
Video task task_xxx | status=in_progress | progress=42% | waited=20s
```

如果服务端没有返回 `progress`，也会显示当前 `status` 和已等待时间。
如果一直显示 `progress=0%`，通常表示任务还在 `queued` 排队，或者服务端只在完成时
才更新进度；只要状态还在变化或没有超时，命令会继续等待。

轮询过程中如果出现临时网络断开，命令会显示类似下面的重试信息并继续查询：

```text
Video task task_xxx | status=poll_error | attempt=1 | error=<urlopen error ...> | waited=30s
```

如果等待超时，工具会保存最后一次状态，并打印继续查询命令。你也可以手动查询：

```bash
python3 llm_tester.py video-status task_xxx
```

## 3. 返回格式说明

工具会自动识别常见返回格式：

- 文本：`choices[0].message.content`、`choices[0].text`、`output_text`
- 图片/视频：递归查找 `b64_json`、`url`、`image_url`、`video_url`、`file_url`

注意：部分 OpenAI-compatible 网关或 LiteLLM 转发的模型不支持
`response_format`。默认配置已经不带这个参数；如果你手动添加后遇到
`UnsupportedParamsError`，删掉它即可。

Agnes 的图生图接口走 `/images/generations`，输入图放在
`extra_body.image` 里，所以 `config.json` 的 `image_to_image` 使用：

```json
{
  "endpoint": "/images/generations",
  "model": "agnes-image-2.1-flash",
  "input_mode": "json_url",
  "payload": {
    "size": "1024x768",
    "extra_body": {
      "response_format": "url"
    }
  }
}
```

默认命令使用 `--input 图片名`，工具会从 `input/` 目录读取图片，并转成
`data:image/...;base64,...` 放入 `extra_body.image`。如果服务端只接受公网
图片 URL，可以改用 `--image-url`：

```bash
python3 llm_tester.py image-edit "把这张图改成赛博朋克风格" --image-url "https://example.com/input-image.png"
```

`--image-url` 可以重复传多个图片 URL。

图片生成视频也使用同样逻辑：`video` 命令不加 `--input` 时只按文本生成视频；
加 `--input 图片名` 时会从 `input/` 目录读取图片，并把图片放到视频请求的
`extra_body.image` 中。`--input` 可以重复传多张图。也可以用 `--image-url`
传公网图片 URL。

Agnes 的视频接口使用 `/videos`，配置示例：

```json
{
  "endpoint": "/videos",
  "model": "agnes-video-v2.0",
  "payload": {
    "num_frames": 121,
    "frame_rate": 24
  },
  "status_endpoint": "/videos/{id}",
  "poll_interval_seconds": 5,
  "max_wait_seconds": 1800,
  "max_poll_errors": 5
}
```

如果你的接口返回格式比较特殊，先看 `outputs/*-response.json`，然后在
`multimodal_tester/media.py` 或 `multimodal_tester/client.py` 里补一个解析规则即可。

## 4. 本地测试

```bash
python3 -m unittest discover -s tests
```
