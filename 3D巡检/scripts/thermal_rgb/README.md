# 循环水泵房热巡检

启动平台后点击「泵房热巡检（RGB + 红外）」，或在下载的仓库里双击 [thermal.html](../../frontend/public/thermal.html)。页面内含完整样例，可离线运行。切换 RGB 原色、红外、融合和热区检测时使用同一份三维几何。融合模式可以调整透明度，点击下方关键帧可复核同期的可见光图与热图。

## 数据与边界

两路合成视频使用相同的内参、视点和时间轴。VGGT-1B 只接收 7 张 RGB 关键帧，输出相机参数和深度。按深度置信度和泵房范围裁剪后，分别从同帧同像素的模拟温度矩阵读取当前值和基线。点云含多视角重复采样，坐标为相对尺度。不同视角记录同一工况，温升来自预设基线。

每帧按阈值提取热区，用 5×5 闭运算连接邻近像素。保留至少 16 个达阈值像素且有可用深度的区域，取靠近中心的有效采样点做三维标记。界面按画面分区标注端子和电机。58 °C 是演示参数。实际设备需另行标定相机、校验遮挡和工况，样例不能证明现场测温或故障诊断精度。

## 从源码生成

预构建页面无需执行以下步骤。重新生成时使用 Windows、MinGW-w64、Python 3.11+、可导入的 [官方 VGGT](https://github.com/facebookresearch/vggt) 和 VGGT-1B 的 model.pt。推理环境参考 [requirements-vggt.txt](../../backend/requirements-vggt.txt)。在本目录执行以下命令，并将权重路径换成本机路径。

```powershell
python -m pip install opencv-python imageio-ffmpeg
g++ -shared -static -O3 render.cpp -o render.dll
python scene.py
python generate.py
python infer.py "D:\models\model.pt"
python build.py
python export.py
python ui.py
```

- scene.py 和 generate.py 分别写出红外与可见光视频、配对帧和模拟温度矩阵。
- 有 camera_depth_cache.npz、配对帧和温度矩阵时，可从 build.py 开始，免去重新推理。
- export.py 导出 pump_RGB_T.ply，含 RGB、温度、基线、温升和来源帧。ui.py 将数据嵌入模板，生成 FieldDelta.html。
- 更新平台时将 FieldDelta.html 复制到 ../../frontend/public/thermal.html，再在 frontend 目录运行 npm run build。
