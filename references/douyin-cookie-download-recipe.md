# 抖音视频下载完整配方 + 录屏遮挡处理（2026-09-08验证通过）

## 背景
用户要下载抖音/视频号视频（财经视频分析、喜爱的内容）。yt-dlp直接下载抖音返回403（需要cookie）。

## 抖音下载五步法（实测通过）

```
1. yt-dlp直下 → 403 "Fresh cookies are needed"（抖音要游客cookie）

2. browser_navigate打开视频页(https://www.douyin.com/video/<id>)
   - 等几秒让页面加载, video元素出现(blob:src=正在播放)

3. 可选: browser_console查performance API确认视频CDN地址
   performance.getEntriesByType('resource').filter(e => e.name.includes('zjcdn'))
   → v5-dy-ov-experiment.zjcdn.com/.../video/tos/... 就是视频源

4. browser_cdp Storage.getCookies 提取游客cookie
   关键8条: ttwid / odin_tt / s_v_web_id / __ac_nonce / __ac_signature /
   passport_csrf_token / UIFID_TEMP / is_dash_user
   写成Netscape格式:
   .douyin.com\tTRUE\t/\tTRUE\t<expires>\t<name>\t<value>

5. yt-dlp --cookies <cookie文件> --extractor-args "douyin:api=playback" -f "bytevc1_720p_*"
   ⚠️ 关键: 必须加 --extractor-args "douyin:api=playback" 走playback API格式(h265)
   直连格式(h264_720p)即使带cookie也403
   h265版约29MB(h264版56MB, 同画质体积减半)
```

## 微信视频号(sph链接)——四层验证全死路,别再试

```
死路1: yt-dlp → Unsupported URL(视频号无extractor)
死路2: 服务端curl页面 → 2.6KB JS壳,视频靠客户端API加载
死路3: 浏览器打开+抓stodownload链接 → fetch回来71KB的image/jpg(是封面海报不是视频)
死路4: hook fetch/XHR全部网络请求 → 0个视频请求(页面根本不加载视频)
铁证: 页面文字自己写着"可扫码前往微信观看此内容"——预览版设计就不给视频
用户提供的wr_skey等cookie也无效(那是微信读书/网页版域的,不是channels域)
```

## 用户方案(视频号想下载时): 
1. **手机录屏**(最简单, 但有遮挡→见下)
2. **搬运链接**(抖音/B站搜同款关键词, 开放平台可下)
3. 安卓HttpCanary抓包(麻烦但100%原画)

## 录屏遮挡三解法
1. **录前关弹幕**: 视频号播放页→"..."→弹幕开关→关→再录
2. **录后裁剪(ffmpeg, 我来做)**: crop滤镜裁掉上下边(如crop=iw:ih*0.85:0:ih*0.10), delogo去角标水印
3. **转GIF/抽帧**: 只留精彩片段时

## 部署信息
- ReClip: /home/admin/reclip (venv, Flask@localhost:8899, 下载到downloads/)
- 启动: cd /home/admin/reclip && ./venv/bin/python app.py (重启后需手动起)
- reclip.sh会检查系统yt-dlp失败——直接用venv的python跑app.py绕过
- 用户说"reclip 下载<URL>"时代执行(用户无浏览器界面)
