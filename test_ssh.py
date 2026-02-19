#!/usr/bin/env python3
"""Test script para probar SSH commands sin necesidad del servidor MCP"""

import sys
import json
import os
import logging
import paramiko
import socket
import time

# Configurar logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Cargar variables de entorno
from dotenv import load_dotenv
load_dotenv()

from pydantic import BaseModel, Field
from typing import List, Optional

# Configuración por defecto
EVE_IP = os.getenv("EVE_IP", "192.168.56.101")
EVE_VM_USER = os.getenv("EVE_VM_USER", "root")
EVE_VM_PASSWORD = os.getenv("EVE_VM_PASSWORD", "eve")

class SSHCommandParams(BaseModel):
    host: str = Field(default=EVE_IP)
    username: str = Field(default=EVE_VM_USER)
    password: str = Field(default=EVE_VM_PASSWORD)
    port: int = Field(default=22)
    commands: Optional[List[str]] = Field(default=None)

def test_ssh_config():
    """Test de configuración"""
    print("\n" + "="*70)
    print("TEST: Comandos de configuración")
    print("="*70)
    
    try:
        logger.info(f"Conectando a 192.168.1.1...")
        client = paramiko.SSHClient()
        client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        client.connect("192.168.56.10", username="admin", password="Passw123!", timeout=10)
        logger.info("✅ Conexión exitosa")
        
        # Abrir sesión interactiva + helpers
        transport = client.get_transport()
        channel = transport.open_session()
        channel.invoke_shell()
        channel.settimeout(1.0)

        def read_until_prompt(max_total_time=25.0):
            buf = ""
            start = time.time()
            quiet = 0
            while time.time() - start < max_total_time:
                try:
                    if channel.recv_ready():
                        chunk = channel.recv(4096)
                        if not chunk:
                            quiet += 1
                            time.sleep(0.1)
                            continue
                        text = chunk.decode('utf-8', errors='ignore')
                        buf += text
                        if "--More--" in text:
                            channel.send(" ")
                            time.sleep(0.05)
                        quiet = 0
                    else:
                        quiet += 1
                        time.sleep(0.15)
                except socket.timeout:
                    quiet += 1
                    time.sleep(0.15)
                if quiet >= 10:
                    # Heurística de fin: prompt
                    if (
                        ">" in buf or "#" in buf or "(config" in buf
                    ):
                        break
            return buf

        time.sleep(0.3)
        initial = read_until_prompt(max_total_time=3.0)
        logger.info(f"Prompt inicial: {len(initial)} bytes")
        # Desactivar paginación
        channel.send("terminal length 0\n")
        _ = read_until_prompt(max_total_time=2.0)
        
        # Comandos a ejecutar (del LLM)
        commands = [
            "! ---------- Interface GigabitEthernet0/0 ----------",
            "interface GigabitEthernet0/0",
            " ip address 192.168.1.1 255.255.255.0",
            " no shutdown",
            "!",
            "! ---------- Interface GigabitEthernet0/1 ----------",
            "interface GigabitEthernet0/1",
            " ip address 10.0.0.1 255.255.255.252",
            " no shutdown",
            "!",
            "! ---------- OSPF configuration ----------",
            "router ospf 1",
            " router-id 1.1.1.1",
            " network 192.168.1.0 0.0.0.255 area 0",
            " network 10.0.0.0 0.0.0.3 area 0",
            "!",
            "! ---------- Save the configuration ----------",
            "end",
            "write memory"
        ]
        
        # Enviar comandos
        full_output = ""
        for i, cmd in enumerate(commands):
            if not cmd or not cmd.strip():
                logger.info(f"Comando {i+1}: (vacío, saltando)")
                continue
            # Detectar timeouts adaptativos
            cmd_lower = cmd.strip().lower()
            if cmd_lower in ("!", "exit", "end") or cmd_lower.startswith("!"):
                timeout = 1.0
            elif cmd_lower.startswith(("interface ", "router ", "line ")):
                timeout = 3.0
            elif cmd_lower.startswith(("write", "copy ")):
                timeout = 15.0
            else:
                timeout = 8.0
            
            logger.info(f"Comando {i+1}/{len(commands)}: {cmd} (timeout: {timeout}s)")
            channel.send(cmd + "\n")
            out = read_until_prompt(max_total_time=timeout)
            full_output += out
        
        channel.close()
        client.close()
        
        print(f"\n✅ SUCCESS: True")
        print(f"Comandos ejecutados: {len(commands)}")
        print(f"Output total: {len(full_output)} bytes")
        print(f"\nSalida:\n{full_output[:1000]}")
        
        return True
        
    except Exception as e:
        logger.error(f"❌ Error: {e}")
        import traceback
        logger.error(traceback.format_exc())
        return False

if __name__ == "__main__":
    # Test 1: configuración básica
    ok1 = test_ssh_config()

    # Test 2: show running-config completo
    print("\n" + "="*70)
    print("TEST: show running-config (salida completa)")
    print("="*70)
    try:
        logger.info(f"Conectando a 192.168.56.10...")
        client = paramiko.SSHClient()
        client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        client.connect("192.168.56.10", username="admin", password="Passw123!", timeout=10)
        transport = client.get_transport()
        channel = transport.open_session()
        channel.invoke_shell()
        channel.settimeout(1.0)

        def read_until_prompt(max_total_time=60.0):
            buf = ""
            start = time.time()
            quiet = 0
            while time.time() - start < max_total_time:
                try:
                    if channel.recv_ready():
                        chunk = channel.recv(4096)
                        if not chunk:
                            quiet += 1
                            time.sleep(0.1)
                            continue
                        text = chunk.decode('utf-8', errors='ignore')
                        buf += text
                        if "--More--" in text:
                            channel.send(" ")
                            time.sleep(0.05)
                        quiet = 0
                    else:
                        quiet += 1
                        time.sleep(0.15)
                except socket.timeout:
                    quiet += 1
                    time.sleep(0.15)
                if quiet >= 10 and (">" in buf or "#" in buf or "(config" in buf):
                    break
            return buf

        # Preparar sesión y desactivar paginación
        time.sleep(0.3)
        _ = read_until_prompt(3.0)
        channel.send("terminal length 0\n")
        _ = read_until_prompt(2.0)

        # Ejecutar show running-config
        channel.send("show running-config\n")
        output = read_until_prompt(60.0)
        channel.close()
        client.close()

        print(f"\n✅ SUCCESS: True")
        print(f"Output total: {len(output)} bytes")
        print(f"\nSalida (primeros 2000 chars):\n{output[:2000]}")
        ok2 = True
    except Exception as e:
        logger.error(f"❌ Error en show running-config: {e}")
        ok2 = False

    print("\nResumen:")
    print(f"Config test: {'OK' if ok1 else 'FAIL'} | Show run: {'OK' if ok2 else 'FAIL'}")
