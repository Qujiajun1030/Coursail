# 发布 Coursail 0.4.0

[CI and wheels](../.github/workflows/ci.yml) 在 PR、推送 `main`、手动运行和推送 `v*` 标签时检查 Rust 并构建三个 wheel。**只有推送与包版本完全一致的稳定版标签**（例如 `v0.4.0`）才会触发 GitHub Release，手动运行只验证、不发布。流程不上传 PyPI。0.3.0 的标签校验使用了无效的 REST 引用，未产生二进制发行版；0.3.1 改用 Git 原生查询，并保留原标签。

| 目标 | 构建方式 | 安装包标识 |
| --- | --- | --- |
| Windows x64 | Windows Server 2025、MSVC | `win_amd64` |
| Linux x64 | manylinux 2.28 容器，Ubuntu 主机安装验证 | `manylinux_2_28_x86_64` |
| macOS Apple Silicon | macOS 15 ARM64 原生构建 | `macosx_*_arm64` |

这是 CPython `cp311-abi3` 发行包，使用常规 GIL 版 CPython 3.11 或更高版本。流水线在 3.11 上验证，不表示测试了每个 Python 版本。Linux 目标要求 glibc 2.28+，不含 Alpine/musl。macOS 最低系统版本以生成的 wheel 文件名为准。

## 发布前

1. 同步 [Python 项目版本](../pyproject.toml)、[SDK 版本](../coursail/__init__.py)、[独立内核](../core/Cargo.toml)、[绑定版本](../native/Cargo.toml) 和 [Cargo 锁文件](../Cargo.lock) 中的 `coursail-core` 与 `coursail-native` 版本。只修改项目本身版本时，不要顺带刷新全部第三方依赖。
2. 在分支上运行 `cargo fmt --all --check` 和 `cargo test --workspace --locked`。需要常规 CPython 开发库；Linux 使用 `libssl-dev` 和 `pkg-config`。不要全局导出 `PYO3_BUILD_EXTENSION_MODULE`：Unix 上这会禁止 Rust 测试链接 libpython。仅构建扩展时，由 maturin 1.9.4+ 或 [源码构建脚本](../build.py) 设置。详见 [PyO3 构建说明](https://pyo3.rs/v0.29.0/building-and-distribution.html#the-pyo3_build_extension_module-environment-variable)。
3. 合并前检查三个平台的安装测试、Rust 测试和版本校验结果。可在 Actions 页面手动运行完整流程。Linux 的 `native-tls` 需要在 manylinux 容器内安装 OpenSSL 开发库，保留 maturin 默认的外部动态库检查和修复。遇到动态库错误应检查其打包与加载路径，不能用 `--auditwheel skip` 跳过。若发行包捆绑 OpenSSL，系统更新不会替代包内副本，须跟踪上游维护更新并适时重发。
4. 限制 `v*` 标签的创建、移动和删除权限；只对已审查的提交打标签。仓库需允许发布作业使用 `GITHUB_TOKEN` 写入 Releases。工作流固定 Action 提交哈希，升级时同时核对注释版本和上游提交。构建镜像与系统包仍随上游变化，不能据此声称字节级可复现。

## 标签与验证

维护者确认当前提交已通过检查后，在干净的主分支执行一次：

```bash
git switch main
git pull --ff-only origin main
git status --short
git log -1 --oneline
git tag -a v0.4.0 -m 'Coursail 0.4.0'
git push origin refs/tags/v0.4.0
```

每个平台先将唯一 wheel 安装到源码目录外的新虚拟环境，运行 `python -m pip check` 和 `python -I -m coursail demo --json`。只有退出成功、JSON 中 `status` 为 `succeeded` 且含三次运行报告才继续。之后安装可选表格依赖，用 Node.js 24 运行完整 Python 测试。通过的平台会上传独立 Actions 制品（保留 14 天）。

只有 Rust 和三个 wheel 作业全部通过，才进入具备 `contents: write` 的发布作业。它不检出源码、不执行 wheel；只下载本次运行的制品、检查制品摘要及版本/平台集合、生成并复核 `SHA256SUMS`、检查标签仍指向触发提交，再使用 GitHub CLI 创建 [Release](https://github.com/Qujiajun1030/Coursail/releases)。不会重编译、覆盖已有正式发布物或自动推送标签。

## 下载与验收

用户从同一 Release 下载对应平台的 wheel 和 `SHA256SUMS`。在只含这一份 wheel 的空目录中核对：

```bash
# Linux（GNU coreutils）
sha256sum --check --ignore-missing SHA256SUMS
# macOS：将输出与 SHA256SUMS 中对应文件名的哈希逐字符比较
shasum -a 256 coursail-*.whl
```

```powershell
# Windows：与 SHA256SUMS 中对应文件名的哈希比较，忽略大小写
Get-FileHash .\coursail-*.whl -Algorithm SHA256
```

确认一致后，在**源码目录外**的新 Python 3.11+ 虚拟环境中，执行 `python -m pip install ./实际下载的文件名.whl`，再执行 `python -I -m coursail demo --json`。校验和只能检查内容是否一致，不替代对发布来源的核实。

## 失败处理

- 单个平台未通过时不会发布。先检查失败作业的构建、安装和 demo 日志。临时故障可在同一次 Actions 运行中重跑失败作业；若制品已过期，重新运行全部作业。
- 发布步骤若因权限或上传中断失败，先核对标签指向、已有 Release/草稿及附件；不要盲目覆盖。确认只有不完整草稿时，维护者可清理该草稿并重跑原作业，保留标签。
- 若需要修改代码或修复已发布版本，请递增版本并推送新标签，不复用旧版本号、不移动旧标签。
