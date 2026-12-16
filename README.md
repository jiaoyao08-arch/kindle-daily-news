# 墨境云端日报 · 0 元免电脑自动生成 Kindle 新闻与天气

利用 GitHub Actions 免费云端每小时自动抓取最新热点新闻与实时天气，生成 `1072 × 1448` 16 阶墨水屏灰度图并发布到 `output` 分支（同时支持 **GitHub Pages** 和国内极速 **jsDelivr CDN**）。

## 3 分钟上线步骤

1. 在 GitHub 上新建一个**公开（Public）仓库**，例如 `kindle-daily-news`。
2. 在本文件夹打开终端，把代码推上去（把下面 `<你的用户名>` 换成你的 GitHub 用户名）：
   ```bash
   git init -b main
   git add .
   git commit -m "init kindle daily news"
   git remote add origin https://github.com/<你的用户名>/kindle-daily-news.git
   git push -u origin main
   ```
3. 在 GitHub 网页打开该仓库：
   - 点顶部 **Actions** → 点左侧 **Update Kindle Daily News & Weather** → 点右侧 **Run workflow** 手动触发首次生成（约 40 秒完成）；
   - 点顶部 **Settings → Pages → Branch**，选择 **`output`** 分支 `/ (root)` 点 **Save**（约 1 分钟生效）。
4. 之后你就拥有两个永久免费的实时图片地址（每小时自动更新）：
   - GitHub Pages：`https://<你的用户名>.github.io/kindle-daily-news/daily.png`
   - 国内 CDN 加速：`https://cdn.jsdelivr.net/gh/<你的用户名>/kindle-daily-news@output/daily.png`

## 自定义城市与新闻源
直接修改 `config.json` 里的 `city`（支持上海/北京/杭州/深圳等 24 个城市）和 `news_source`（支持 `中新网要闻` / `36氪` / `IT之家` / `少数派` / `联合早报`），提交即可自动生效。

## 对接 Kindle
在 Kindle 根目录的 `D:\mojing_config.txt` 里填上：
```ini
CLOUD_NEWS_URL=https://cdn.jsdelivr.net/gh/<你的用户名>/kindle-daily-news@output/daily.png
CLOUD_NEWS_FALLBACK=https://<你的用户名>.github.io/kindle-daily-news/daily.png
```
之后 Kindle 只要连着任意 Wi-Fi，每小时就会自动静默拉取最新一页《墨境每日速览》插入你的知识卡片轮播中；出门断网时自动跳过，照常轮播本地 90 张卡片！

