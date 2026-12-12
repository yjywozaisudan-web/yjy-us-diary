# YJY美股日记 · 源码目录

这个目录只放**程序源码**，用来在两台笔记本之间同步代码。

- 办公室笔记本：`DESKTOP-DCGTTDJ`
- 宿舍笔记本：`YJY`

## 千万别提交的东西

`美股跟踪数据.json`（持仓、交易、转账全在里面）、`美股跟踪.exe`、`手机版_美股跟踪.html` 都属于本机数据/产物，**不要进仓库**。仓库是公开的，一旦提交等于把持仓公开。根目录的 `.gitignore` 已经挡掉这些文件名，但仍要自己看一眼 `git status`。

## 两边怎么拿最新源码

每个机器的 `桌面\美股跟踪\源码` 都是一个只跟踪本目录的稀疏仓库，拉取只要一条命令：

```
cd %USERPROFILE%\Desktop\美股跟踪
git pull
```

只会更新 `源码\` 下的文件，不会碰桌面上的 exe、数据 json、手机版 html。

## 改完代码怎么提交

在办公室或宿舍任一台：

```
cd %USERPROFILE%\Desktop\美股跟踪
git add 源码
git commit -m "说明这次改了什么"
git push
```

另一台 `git pull` 即可。

## 打包

```
python -m PyInstaller --noconfirm 源码\美股跟踪.spec
```

`hiddenimports` 必须含 `mobile_export`、`yjy_update`、`watchlist`，否则打出来的 exe 打开会缺模块。

## 文件说明

| 文件 | 作用 |
|---|---|
| `us_stock_tracker.py` | 主程序（PySide6 单文件），所有页签和逻辑都在这里 |
| `watchlist.py` | 拟加仓：29 只默认自选、中文名、Yahoo 抓取与重试 |
| `yjy_update.py` | 版本常量、GitHub Release 检查与一键更新 |
| `mobile_export.py` | 生成手机版单文件 HTML |
| `美股跟踪.spec` | PyInstaller 打包配置 |
