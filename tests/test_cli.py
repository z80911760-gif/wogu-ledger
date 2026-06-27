from click.testing import CliRunner
from cli import cli


def test_init_command():
    """测试init命令"""
    runner = CliRunner()
    result = runner.invoke(cli, ['init'])
    assert result.exit_code == 0
    assert '初始化成功' in result.output


def test_import_command_missing_file():
    """测试import命令缺少文件"""
    runner = CliRunner()
    result = runner.invoke(cli, ['import-data', '--type', 'taobao', '--file', 'nonexistent.xlsx'])
    assert result.exit_code != 0


def test_report_command():
    """测试report命令"""
    runner = CliRunner()
    result = runner.invoke(cli, ['report', '--date', '2026-06-17'])
    assert result.exit_code == 0