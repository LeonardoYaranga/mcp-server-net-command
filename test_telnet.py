import asyncio
from server import TelnetCommandParams, execute_telnet_command

async def test_telnet():
    params = TelnetCommandParams(
        ip="192.168.56.101",
        port=32769,
        commands=["no","enable", "show running-config"],
        timeout=5,
        connect_timeout=10,
        enable_password=None  # Cambia a "cisco" si se necesita
    )
    result = await execute_telnet_command(params)
    print(result)
    

async def test_telnetFullConfig():
    params = TelnetCommandParams(
        ip="192.168.56.101",
        port=32769,
        commands=[
            "enable",
            "configure terminal",
            "interface g0/0",
            "ip address 192.168.1.1 255.255.255.0",
            "no shutdown",
            "exit",
            "interface g0/1",
            "ip address 10.0.0.1 255.255.255.252",
            "no shutdown",
            "exit",
            "router ospf 1",
            "router-id 1.1.1.1",
            "network 192.168.1.0 0.0.0.255 area 0",
            "network 10.0.0.0 0.0.0.3 area 0",
            "exit",
            "do wr"
        ],
        timeout=5,
        connect_timeout=10,
        enable_password=None  # Cambia a "cisco" si se necesita
    )
    result = await execute_telnet_command(params)
    print(result)

if __name__ == "__main__":
    asyncio.run(test_telnet())