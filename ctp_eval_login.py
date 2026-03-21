from vnpy_ctp import CtpGateway
from vnpy_scripttrader import init_cli_trading
import time


def main():
    engine = init_cli_trading([CtpGateway])

    ctp_setting = {
        "用户名": "12345678",                          # 评测账号
        "密码": "CS123456",                           # 评测密码
        "经纪商代码": "6666",                         # BrokerID
        "交易服务器": "tcp://61.186.254.131:42205",   # 评测交易前置
        "行情服务器": "tcp://61.186.254.131:42213",   # 评测行情前置
        "产品名称": "client_zzhjiyin_1.0.0",          # AppID
        "授权编码": "MDWKICF8R2V82JQJ",               # AuthCode
        "产品信息": "",                               # 可留空
        "柜台环境": "仿真",                           # ⭐ 新增：不是“实盘”就会当成测试/仿真
    }

    print("开始连接 CTP 评测系统，请留意终端日志输出...")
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
