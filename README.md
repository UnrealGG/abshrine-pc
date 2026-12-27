# AB神社 PC 移植版（非官方）

把 Android APK《AB神社》v2.4.7（包名 `com.Aier`，E4A 开发）静态脱壳后重新实现的 Windows 桌面版。
纯 Python 标准库 + 本机 Chrome/Edge 应用窗口，**不需要 Android 模拟器**。

## 功能

- 瀑布流浏览：2212 条内容，12 条/页翻页
- 点击播放：本地代理带 UA/Cookie 的 HTML5 播放器，0.5x~2x 倍速
- 搜索 / 无限阅读 / 下载（VIP 功能，破解方法见下）
- 右键卡片：复制标题 / 下载视频（保存到 `%USERPROFILE%\Downloads\AB神社\`）
- 菜单：输入卡密 / 到期时间 / AB赞助 / QQ频道 / 关于

## 运行

1. 下载 Releases 里的 `ABShrine-PC-v1.0.0.zip` 并解压
2. 双击 `AB神社.exe`（保持 `_internal` 同目录）

用本机 Chrome（优先）或 Edge 的 `--app` 独立窗口显示，无地址栏。

从源码运行 / 重新打包：

```bash
python app.py
pip install pyinstaller
python -m PyInstaller --onedir --windowed --name "AB神社" --icon web\assets\app.ico --add-data "web;web" app.py
```

## 逆向来源

- `AndroidManifest.xml`：`com.Aier`，v2.4.7，入口 `com.e4a.runtime.android.StartActivity`，SecShell 加固
- 静态脱壳：
  - `libSecShell.so` 是自加密 ELF → 用 Unicorn 模拟 `DT_INIT` 引导桩解出代码
  - `assets/classes0.jar`：前 `0x20000` 字节 RC4（key = `BASE16 ⊕ "com.Aier"`），其余 XOR `0xAC` → ZIP → `classes.dex`（3.3MB）
  - jadx 反编译出 `com.Aier.主窗口` / `com.Aier.主界面`
- 业务接口：
  - 配置：`GET https://abyz.ren/ab/encryption` → hex → RC4（key `5211314`）→ GBK JSON
  - 列表：`GET`「封面」URL → 取 `@！@` 之间 → 每行 `封面图@标题@视频地址`（2212 条）
  - 视频：直链，带配置里的 UA / Cookie 请求头

## 会员机制与破解方法（本地 VIP）

原版「会员」**没有服务端校验，是纯客户端布尔开关 `f49`**（反编译后字段名，原意「神」）：

- `com.Aier.主界面.m28(验证站, 卡密, 设备码)` 向验证站 POST
  `user=<18位卡密>&password=&udid=<设备码>&time=<秒级时间戳>`；
  返回含「登录成功」且 `state == "y"`、`vipExpTime` 未过期 → 把 `f49 = true`，并写 `/Android/data/com.Aier/AB卡密储存.ini`。
- 所有门禁只看 `f49`：搜索（`m6GIF7$`）、无限阅读（`m181$`）、下载（`m171$`）都只是一个 if 判断；
  内容列表接口和视频直链本身不鉴权。**改客户端开关即可，不需要动服务器。**

### 对本移植版（最简单）

把 `app.py` 的 `vip_status()` 直接改成返回 VIP：

```python
def vip_status(refresh=False):
    return {'ok': True, 'vip': True, 'exp': 4102444800, 'exp_text': '2100-01-01 00:00:00',
            'has_card': False, 'masked': '', 'udid': pc_udid(), 'msg': '本地已解锁'}
```

改完按上面的命令重新打包，得到「VIP 本地解锁版」：右上角显示 `VIP 至 2100-01-01`，搜索 / 无限阅读 / 下载全部可用。

### 对原 APK

脱壳后反编译 `com.Aier.主界面`，把 `f49`（boolean，字段名「神」）的初始值或 `m28` 验证后的赋值改为 `true`，重打包签名即可；
或者 hook 验证函数直接返回成功（服务端不设防）。

## 免责声明

非官方移植，仅供个人学习与技术交流；内容与接口来自原应用服务器，版权归原作者所有。请勿传播或商用。
