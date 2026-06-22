### Requirement: Git pre-push hook 自动执行质量检查
系统 SHALL 在 `git push` 命令执行前自动运行质量检查脚本，检查不通过时阻止推送。

#### Scenario: 测试全部通过且代码检查无问题
- **WHEN** 开发者执行 `git push` 命令
- **THEN** 系统自动运行 ruff 代码检查和 pytest 单元测试/功能测试
- **THEN** 所有检查通过后推送正常执行

#### Scenario: 单元测试失败
- **WHEN** 开发者执行 `git push` 命令
- **WHEN** pytest 测试存在失败用例
- **THEN** 系统显示失败的测试名称和错误信息
- **THEN** 推送被阻止，退出码非零

#### Scenario: ruff 代码检查发现问题
- **WHEN** 开发者执行 `git push` 命令
- **WHEN** ruff 检查发现代码风格或语法问题
- **THEN** 系统显示 ruff 报告的问题列表
- **THEN** 推送被阻止，退出码非零

### Requirement: 支持 --no-verify 跳过检查
系统 SHALL 允许开发者通过 `--no-verify` 参数跳过 pre-push hook 检查。

#### Scenario: 使用 --no-verify 跳过检查
- **WHEN** 开发者执行 `git push --no-verify` 命令
- **THEN** 系统跳过质量检查，直接执行推送

### Requirement: Hook 安装脚本
系统 SHALL 提供安装脚本，将 hook 文件部署到 `.git/hooks/` 目录。

#### Scenario: 首次安装 hook
- **WHEN** 开发者运行 `python scripts/install_hooks.py`
- **THEN** 系统将 pre-push hook 安装到 `.git/hooks/pre-push`
- **THEN** hook 文件具有可执行权限
- **THEN** 终端输出安装成功信息

#### Scenario: 重复安装 hook
- **WHEN** hook 已存在时再次运行 `python scripts/install_hooks.py`
- **THEN** 系统覆盖现有 hook 并提示更新成功

### Requirement: 质量检查脚本提供统一入口
系统 SHALL 提供独立的质量检查脚本 `scripts/quality_check.py`，整合所有检查步骤。

#### Scenario: 手动运行质量检查
- **WHEN** 开发者运行 `python scripts/quality_check.py`
- **THEN** 系统依次执行 ruff 检查和 pytest 测试
- **THEN** 所有检查通过时退出码为 0

#### Scenario: 质量检查发现多个问题
- **WHEN** 开发者运行 `python scripts/quality_check.py`
- **WHEN** ruff 和 pytest 均发现问题
- **THEN** 系统显示所有问题的汇总信息
- **THEN** 退出码非零

### Requirement: pytest 配置集中管理
系统 SHALL 在 `pyproject.toml` 中配置 pytest 默认参数。

#### Scenario: 直接运行 pytest 无需额外参数
- **WHEN** 开发者运行 `pytest` 命令（不带参数）
- **THEN** pytest 自动发现 `tests/` 目录下的所有测试文件
- **THEN** 输出使用 verbose 格式，显示每个测试的详细结果

### Requirement: Hook 跨平台兼容
质量检查 hook SHALL 在 Windows（Git Bash）、Linux 和 macOS 环境下正常工作。

#### Scenario: Windows Git Bash 环境
- **WHEN** 开发者在 Windows Git Bash 中执行 `git push`
- **THEN** pre-push hook 正常执行质量检查

#### Scenario: Linux/macOS 环境
- **WHEN** 开发者在 Linux 或 macOS 终端中执行 `git push`
- **THEN** pre-push hook 正常执行质量检查
