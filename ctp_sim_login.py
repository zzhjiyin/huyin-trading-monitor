# -*- coding: utf-8 -*-
"""
ctp_sim_login.py

使用 vn.py 的 ScriptTrader + CtpGateway
连接“仿真系统”的 CTP 交易/行情前置，只做登录测试。
"""

import time

from vnpy_ctp import CtpGateway
from vnpy_scripttrader import init_cli_trading


def main():
    """
    初始化 vn.py 的脚本交易引擎，然后连接 CTP 仿真系统。
    """
    engine = init_cli_trading([CtpGateway])

    # ===== 仿真系统参数 =====
    ctp_setting = {
        "用户名": "50004711",                         # 仿真账号
        "密码": "P12345678",                        # 仿真密码（你给的是末尾有 t）
        "经纪商代码": "6666",                        # BrokerID
        "交易服务器": "tcp://61.186.254.137:33433",  # 仿真交易前置
        "行情服务器": "tcp://61.186.254.137:33435",  # 仿真行情前置
        "产品名称": "client_zzhjiyin_1.0.0",         # AppID
        "授权编码": "MDWKICF8R2V82JQJ",              # AuthCode
        "产品信息": "",
        "柜台环境": "仿真",                         # 不是“实盘”就会当测试/仿真
    }

    print("开始连接 CTP 仿真系统，请留意终端日志输出...")
    engine.connect_gateway(ctp_setting, "CTP")

    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print("收到 Ctrl+C，准备关闭引擎...")
    finally:
        engine.close()
        print("引擎已关闭，脚本结束。")


if __name__ == "__main__":
    main()
