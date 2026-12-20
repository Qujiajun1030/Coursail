# ⛵ 参与 Coursail · Contributing to Coursail

欢迎用中文或英文提交问题、示例、文档修正和代码。**不需要先写出补丁**，一个可靠的最小复现就很有帮助。

Questions, examples, documentation fixes and code are welcome in Chinese or English. A small, reproducible example helps even without a patch.

## 🐞 报告问题 · Report a bug

1. 说明 Coursail 版本或提交号、操作系统、Python 版本和安装方式。安装 v0.3.0 CLI 后，可在空目录执行以下命令，确认问题是否也出现在内置示例中。
   Include the Coursail version or commit, OS, Python version and installation method. With the v0.3.0 CLI installed, try these commands in an empty directory:

   ```sh
   coursail doctor --json
   coursail demo --json
   ```

2. 用虚构数据和最短脚本展示预期与实际结果。若与续采有关，请写清第一次执行、中断位置及重新启动步骤。
   Use synthetic data and a minimal script. Compare expected and actual results. For recovery issues, include the initial run, interruption point and restart steps.
3. **只贴脱敏后的相关输出。** 不要上传凭据、Cookie、请求头、私人链接、个人路径、原始采集数据、数据库或整个运行目录。
   **Share only redacted excerpts.** Omit credentials, cookies, request headers, private URLs, personal paths, raw records, databases and run directories.

## 💡 提议功能 · Suggest a feature

描述你要交付的数据、当前做法和卡住的地方。举一个输入与预期输出的例子即可，不必提前设计 API。

Tell us what data you need, what you tried and where it falls short. A sample input and expected output are enough; an API design is optional.

## 🧪 本地验证 · Test locally

按 [中文说明](README.md) 或 [English guide](README.en.md) 准备源码构建环境。在虚拟环境中，从仓库根目录执行：
Set up the source build prerequisites from the guides above. In a virtual environment, run from the repository root:

```sh
python -m pip install -r requirements.txt
python build.py --debug
python -m unittest -v
cargo test --locked
```

修改 Excel / Parquet 时，先运行 `python -m pip install -r requirements-formats.txt`。请用本地样本或回环服务器写回归测试，避免依赖在线站点。每个 PR 尽量只解决一个问题，说明测试结果和未运行的检查。

For Excel or Parquet changes, first run `python -m pip install -r requirements-formats.txt`. Use local fixtures or a loopback server for regression tests. Keep each PR focused and report both test results and skipped checks.
