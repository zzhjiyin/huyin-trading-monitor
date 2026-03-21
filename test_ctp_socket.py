# test_ctp_socket.py
import socket

def test_host(ip, port, timeout=3):
    s = socket.socket()
    s.settimeout(timeout)
    try:
        s.connect((ip, port))
        print(f"✅ {ip}:{port} 连接成功")
    except Exception as e:
        print(f"❌ {ip}:{port} 连接失败 -> {e}")
    finally:
        s.close()

if __name__ == "__main__":
    test_host("61.186.254.131", 42205)   # 评测交易前置（之前已验证成功）
    test_host("61.186.254.137", 33433)   # 仿真交易前置
    test_host("61.186.254.137", 33435)   # 仿真行情前置
