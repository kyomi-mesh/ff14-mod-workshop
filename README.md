# FF14 二次加工台

本地兼容测试版 v0.2.5-test.2：修正默认资源或选项组为空时误报「内嵌选项清单不完整」；允许空附加层与可无损保留的非变形区域形态，真实非空多层和受影响形态不强转。若失败请只反馈日志中的 `PMP_JSON=` 或 `MDL_JSON=` 段，勿发送私人路径、付费素材或原包。详见更新记录。

## 下载 Windows 版

到 [Releases](https://github.com/kyomi-mesh/ff14-mod-workshop/releases) 下载 FF14-Mod-Workshop-Windows-v版本号.zip。使用原版 Neolithe Blender DevKit 1.0.0.blend 时请使用 **v0.2.4** 或更新版。旧版提示工程坐标不符的，在新版主界面点「选择 NeoS 工程素体」，重新选原始 .blend；显示「NeoS 已配置」就成功了。

全部解压，保留 EXE 旁的程序组件文件夹，然后双击 `FF14二次加工台.exe`。不需要自己编译，但仍需按使用说明配置依赖。GitHub 的 **Code → Download ZIP** 和 Releases 的 **Source code** 都是源码，不含 EXE。

一个独立的 Windows 工具，用于加工 FF14 的 Penumbra MOD（`.pmp`）。可以一次选多项操作，生成新包，不会覆盖输入包，也不会自动安装或修改游戏插件设置。

- **修膝窝**：给脚槽丝袜局部留出余量，默认 1.0 mm；同一模型里多个已确认的袜样可以合并修。
- **追加平足**：按实际鞋槽路径与脚型匹配，用 NeoS／Rue 配对参照自动追加；缺参照、匹配有歧义或鞋袜不能独立分离会报告原因。可读取内嵌选项或独立 JSON 选项（PMP v3／v4）；真实 Rue 尚未实测。
- **平足丝袜配高跟鞋**：将 A 包的平足袜适配到 B 包的高跟鞋，再生成保留 B 原选项的新包。两边必须使用同一工程素体，且袜子须在脚槽单独建模。自动配鞋不再限定选项名称；按实际 c0201 鞋槽、Bibo 脚皮、袜身、鞋体与工程脚型确认。多个可用搭配请看日志提交一个候选编号。分文件或 v3 包在原选项旁追加穿鞋／不穿鞋和材质组合；内嵌 v4 包使用关联开关。资源不齐或无法分辨时会停止，仍需进游戏验收。本版的 Rue 支持仅针对高跟转平足，不支持 Rue 的 A → B 自动配鞋，不可混用参照。
- **用原贴图＋母模重做**：生成 Blender 预览和贴图，不直接输出整袜 PMP。

[完整更新记录](CHANGELOG.md)

## 使用

需准备 Windows 和 Blender。修膝窝、母模重做或需执行旧校准时另外配置 FF14 TexTools（ConsoleTools.exe）。部分功能另需 XIV Instant Edit、匹配的脚型参照或自备母模。详见[使用说明](先看我_使用说明.txt)。

仓库只放工具源码和文档。不包含游戏或 MOD、模型、贴图、工程素体、母模、脚型或校准数据，也不包含第三方程序。请自行准备有权使用的资源。本项目不是 Square Enix、Penumbra、TexTools 或 XIV Instant Edit 官方产品。

## 从源码编译 Windows 界面

在仓库目录打开 PowerShell。以下命令适用于安装了 .NET Framework 4.x 编译器的 64 位 Windows：

```powershell
& "$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319\csc.exe" /nologo /target:winexe /win32manifest:Workshop.manifest /r:System.Windows.Forms.dll /r:System.Drawing.dll /out:FF14二次加工台.exe Workshop.cs
```

生成的 EXE 须和仓库中的 Python 脚本放在同一目录。运行时使用 Blender 自带的 Python，无需另装 Python 或 AI。

## 许可证

本仓库源码以 [GPL-3.0](LICENSE) 发布。第三方工具及用户自行提供的资源不在本仓库许可证范围内。
