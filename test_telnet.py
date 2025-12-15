import asyncio
from server import TelnetCommandParams, execute_telnet_command

async def test_telnet_router():
    params = TelnetCommandParams(
        
    "response_read_timeout": 15,
    "port": 32769,
    "commands": [
      "show ip interface brief",
      "show ip ospf interface"
    ],
    "ip": "192.168.56.101"
  
    )
    result = await execute_telnet_command(params)
    print(result)
    

async def test_telnet():
    params = TelnetCommandParams(
        ip="192.168.56.101",
        port=32771,  # Puerto para VPCS
        commands=["show ip"],
        timeout=20,
        connect_timeout=20,
  
    )
    result = await execute_telnet_command(params)
    print(result)


if __name__ == "__main__":
    asyncio.run(test_telnet_router())