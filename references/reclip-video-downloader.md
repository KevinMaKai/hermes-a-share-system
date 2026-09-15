# ReClip 媒体下载器 + 微信视频号死路记录 (2026-09-08)

## 部署状态
- 位置: `/home/admin/reclip`(venv: flask + yt-dlp 2026.08.19; 系统已有ffmpeg)
- 启动: `cd /home/admin/reclip && ./venv/bin/python app.py` → Flask @ http://localhost:8899
- 下载目录: `/home/admin/reclip/downloads/`
- 服务器重启后需手动重启(headless无浏览器UI,用户说"reclip 下载 <URL>"时代执行)
- 安装坑: `reclip.sh`前置检查系统`yt-dlp`命令会失败(venv里有但PATH没有)——**直接用venv的python跑app.py绕过**,不要去sudo装全局yt-dlp
- 审批坑: `sudo ln -sf`造全局软链会触发terminal审批超时BLOCKED——别走系统级安装路线

## 🔴 微信视频号(weixin.qq.com/sph/xxx)不可下载 — 四层验证全死路(2026-09-08实测)

用户给了`https://weixin.qq.com/sph/Ag14gOaxY5`(比亚迪印尼工厂视频),排查路径:

| 层 | 尝试 | 结果 |
|---|---|---|
| ① yt-dlp | `./venv/bin/yt-dlp -F <url>` | redirect到channels.weixin.qq.com/finder-preview后 `ERROR: Unsupported URL`(generic extractor) |
| ② 服务端抓页面 | curl直拉 | 只有2.6KB JS壳(单页应用,数据靠客户端API) |
| ③ 浏览器打开+抓视频地址 | browser_navigate + console找stodownload链接 + fetch | stodownload链接fetch回来是**71KB image/jpg=封面海报**,不是视频;去掉图片参数再fetch=HTTP 400 |
| ④ hook网络层 | 覆写window.fetch+XMLHttpRequest.open后点播放 | **0个视频请求被发出** |

**根因: 视频号网页预览版只渲染封面+标题+文字,视频流需要微信客户端鉴权。页面自己写着"可扫码前往微信观看此内容"。** 铁证=hook了全部网络请求后触发播放,没有任何media请求产生。

**结论: 视频号内容不要试下载(浪费8+工具调用)。替代路径: ①用户手机录屏/收藏转发→发来分析 ②问用户看到的关键信息,联网搜同主题文字报道(信息密度反而更高)。**

## 可正常下载
yt-dlp支持的全部站点: YouTube/TikTok/Instagram/X(Twitter)/Reddit/Vimeo/SoundCloud等1000+。财经视频(X/YouTube大佬访谈/财报会)→下载后转写或抽帧OCR,比用户截图信息更完整。

## 🟡 抖音可下载但要走"浏览器cookie法"(2026-09-08实测打通)

用户给`https://v.douyin.com/xxxx/`短链(可爱猫咪视频),`yt-dlp`直下报`403 Fresh cookies needed`。打通配方:

```
① browser_navigate 打开重定向后的完整链接 https://www.douyin.com/video/<数字ID>
   (短链先curl或看yt-dlp日志拿重定向目标)
② 等5秒让页面加载(video元素出现=blob源,说明视频已在播)
③ browser_cdp method='Storage.getCookies' 拿游客cookie
   (关键项: ttwid / odin_tt / s_v_web_id / __ac_nonce / __ac_signature / UIFID_TEMP / passport_csrf_token / is_dash_user)
④ python把cookie写成Netscape格式文件:
   '.douyin.com\tTRUE\t/\tTRUE\t<expires>\t<name>\t<value>' 头两行加 '# Netscape HTTP Cookie File'
⑤ yt-dlp带cookie+playback API:
   ./venv/bin/yt-dlp --no-check-certificates --cookies douyin_cookies.txt \
     --extractor-args "douyin:api=playback" \
     -f "bytevc1_720p_XXXXX-2/mp4" -o "downloads/xx.%(ext)s" <url>
```

**坑:**
- 直连h264格式(`h264_720p`)即使带cookie仍403; **必须`--extractor-args "douyin:api=playback"`走h265格式**(bytevc1_*)才能下
- `-F`列格式时cookie就能过(格式列表拉得到),下载时才暴露直连403——直接一步到位用playback
- cookie是游客态,有效期有限;下次失败重跑步骤③重取
- cookie文件存在`/home/admin/reclip/douyin_cookies.txt`可复用
- browser console在该页面容易被资源加载卡超时——取cookie用browser_cdp的Storage.getCookies,别用document.cookie

## 平台能力边界(实测汇总)
| 平台 | 状态 |
|---|---|
| YouTube/X/TikTok等1000+ | ✅ yt-dlp直下 |
| 抖音 | ✅ 浏览器cookie法(见上) |
| 微信视频号 | ❌ 封闭生态,四层死路,别再试 |

