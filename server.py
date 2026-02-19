
import os
import platform
import logging
import time
import re
import traceback
import socket
import paramiko
import asyncio
from typing import List, Optional
from mcp.server.fastmcp import FastMCP
from pydantic import BaseModel, Field
from dotenv import load_dotenv

# Configurar logging para depuración (debe ir antes de usar logger)
logging.basicConfig(level=logging.DEBUG)
logger = logging.getLogger(__name__)

# Suprimir ruido de pings y otros logs muy verbosos
logging.getLogger("sse_starlette.sse").setLevel(logging.WARNING)
logging.getLogger("paramiko.transport").setLevel(logging.WARNING)
logging.getLogger("mcp.server").setLevel(logging.WARNING)  # MCP info/debug
logging.getLogger("asyncio").setLevel(logging.WARNING)

# Detección automática del sistema operativo para compatibilidad con Telnet
IS_WINDOWS = platform.system() == "Windows"
if IS_WINDOWS:
    try:
        import wexpect as pexpect_module
        USE_POPEN = False
        logger.info("✅ Windows detectado: usapndo wexpect")
    except ImportError:
        from pexpect.popen_spawn import PopenSpawn
        pexpect_module = None
        USE_POPEN = True
        logger.info("⚠️ Windows detectado: wexpect no instalado, usando pexpect.PopenSpawn (instala wexpect para mejor compatibilidad)")
else:
    import pexpect as pexpect_module
    USE_POPEN = False
    logger.info("✅ Linux/Unix detectado: usando pexpect")

# Cargar variables de entorno
load_dotenv()

# Configuración por defecto para EVE-NG
EVE_IP = os.getenv("EVE_IP", "192.168.56.101")
EVE_VM_USER = os.getenv("EVE_VM_USER", "root")
EVE_VM_PASSWORD = os.getenv("EVE_VM_PASSWORD", "eve")
EVE_WEB_USER = os.getenv("EVE_WEB_USER", "admin")
EVE_WEB_PASSWORD = os.getenv("EVE_WEB_PASSWORD", "eve")
DEFAULT_EVE_TMP_PATH = "/opt/unetlab/tmp/*/"  # Ruta por defecto para labs activos
DEFAULT_UNL_LABS_PATH = "/opt/unetlab/labs/"



# Modelos Pydantic para parámetros
class SSHCommandParams(BaseModel):
    """Parámetros para ejecutar comandos SSH en cualquier dispositivo"""
    host: str = Field(
        default=EVE_IP,
        alias="ip",
        description="Host/IP del dispositivo (ej: '192.168.56.101', '192.168.1.1', o 'router.example.com'). Por defecto: EVE_IP de .env"
    )
    username: str = Field(
        default=EVE_VM_USER, 
        description="Usuario para SSH (ej: 'root', 'admin'). Por defecto: EVE_VM_USER de .env"
    )
    password: str = Field(
        default=EVE_VM_PASSWORD, 
        description="Contraseña para SSH (ej: 'eve', 'Passw123!'). Por defecto: EVE_VM_PASSWORD de .env"
    )
    port: int = Field(
        default=22, 
        description="Puerto SSH (por defecto: 22). Ej: 22 para EVE-NG, otros puertos para dispositivos específicos"
    )
    commands: Optional[List[str] | str] = Field(
        default=None, 
        description="""LISTA/ARRAY de comandos a ejecutar. CRÍTICO: Debe ser una lista JSON, NO un string con saltos de línea.
        
        CORRECTO: ["configure terminal", "hostname R1", "interface GigabitEthernet0/0", "exit"]
        INCORRECTO: "configure terminal\\nhostname R1\\ninterface GigabitEthernet0/0\\nexit"
        
        Cada comando debe ser un string separado dentro del array.
        Si llega un string con saltos de línea, se dividirá automáticamente.
        Si None/vacío, solo verifica la conexión SSH.""",
        examples=[["show version"], ["configure terminal", "hostname Router1", "exit"]]
    )

    class Config:
        populate_by_name = True


class TelnetCommandParams(BaseModel):
    """Parámetros para ejecutar comandos Telnet en cualquier dispositivo"""
    host: str = Field(
        default="192.168.56.101",
        alias="ip",
        description="Dirección IP del dispositivo (ej: '192.168.56.101'). Por defecto: EVE_IP"
    )
    port: int = Field(
        ..., 
        description="Puerto Telnet REQUERIDO (ej: 32771 para dispositivos en EVE-NG, 23 para routers estándar)"
    )
    commands: Optional[List[str] | str] = Field(
        default=None, 
        description="""LISTA/ARRAY de comandos a ejecutar. CRÍTICO: Debe ser una lista JSON, NO un string con saltos de línea.
        
        ✅ CORRECTO: ["show version", "show interfaces"]
        ❌ INCORRECTO: "show version\\nshow interfaces"
        
        Cada comando debe ser un string separado dentro del array.
        Si llega un string con saltos de línea, se dividirá automáticamente.
        Si None/vacío, solo verifica conexión.""",
        examples=[["show version"], ["configure terminal", "hostname R1", "exit"]]
    )
    timeout: int = Field(
        default=25, 
        description="Timeout en segundos para operaciones lectura/escritura (defecto: 25)"
    )
    connect_timeout: int = Field(
        default=25, 
        description="Timeout en segundos para establecer conexión (defecto: 25)"
    )
    response_read_timeout: int = Field(
        default=10, 
        description="Tiempo máximo en segundos para leer respuesta de cada comando (defecto: 10, aumentar para salidas largas)"
    )
    
    # NUEVOS PARÁMETROS PARA FLEXIBILIDAD
    initial_wait_timeout: int = Field(
        default=15, 
        description="Tiempo espera inicial para detectar estado del router (5-70 segundos, defecto: 15)"
    )
    router_ready_timeout: int = Field(
        default=45, 
        description="Tiempo máximo para router lento al iniciarse (defecto: 45)"
    )
    adaptive_detection: bool = Field(
        default=True, 
        description="Detectar automáticamente el estado actual del router (defecto: True)"
    )
    inter_command_delay: float = Field(
        default=1.0, 
        description="Pausa en segundos entre comandos para evitar mezclas de output (defecto: 1.0)"
    )
    
    # PATRONES PERSONALIZABLES POR EL LLM
    device_type: str = Field(
        default="auto", 
        description="Tipo de dispositivo: 'auto' (detectar automáticamente), 'cisco_router', 'vpcs', 'linux', o 'custom'. Defecto: 'auto'"
    )
    custom_prompt_patterns: Optional[List[str]] = Field(
        default=None, 
        description="Patrones de prompt personalizados en REGEX (solo si device_type='custom'). Ej: ['VPCS>', 'PC\\\\d+>', 'ubuntu@.*:\\.*\\$']",
        examples=[["VPCS>"], ["PC\\d+>"], ["root@.*:#"]]
    )
    prompt_end_indicator: str = Field(
        default="#>$", 
        description="Caracteres que indican final de prompt. Por defecto '#>$' para Cisco. Use '>' para VPCS, '$#>' para Linux"
    )

    class Config:
        populate_by_name = True


class EveNG(BaseModel):
    """Modelo para una máquina virtual en EVE-NG"""
    host: str = Field(default=EVE_IP, description="Host/IP de la VM de EVE-NG (por defecto: EVE_IP de .env)")
    username: str = Field(default=EVE_VM_USER, description="Usuario para la conexión SSH a EVE-NG (por defecto: EVE_VM_USER de .env)")
    password: str = Field(default=EVE_VM_PASSWORD, description="Contraseña para la conexión SSH a EVE-NG (por defecto: EVE_VM_PASSWORD de .env)")
    port: int = Field(default=22, description="Puerto SSH para EVE-NG (por defecto: 22)")
    web_usr: str = Field(default=EVE_WEB_USER, description="Usuario web de EVE-NG (por defecto: EVE_WEB_USER de .env)")
    web_pwd: str = Field(default=EVE_WEB_PASSWORD, description="Contraseña web de EVE-NG (por defecto: EVE_WEB_PASSWORD de .env)")
    labs_path: str = Field(
        default=DEFAULT_UNL_LABS_PATH,
        description="Ruta para buscar laboratorios en EVE-NG .unl (por defecto: /opt/unetlab/labs/)"
    )
    lab_name: str | None = Field(
        default=None,
        description="Nombre del laboratorio para buscar su .unl file (opcional; si no se proporciona, toma el primer .unl encontrado)"
    )


# Inicializar servidor sin lifespan (para no depender de conexión específica a EVE-NG)
mcp = FastMCP("NetCommandServer")

@mcp.tool(title="Ejecutar Comandos SSH")
def execute_ssh_command(parameters: SSHCommandParams) -> dict:
    """Ejecuta uno o múltiples comandos SSH en un dispositivo remoto (EVE-NG VM, router, etc.) o verifica conexión si no hay comandos.

    IMPORTANTE - MODO INICIAL EN ROUTERS CISCO:
    - La conexión SSH inicia directamente en MODO PRIVILEGIADO (#), NO en modo usuario (>)
    - NO necesitas ejecutar 'enable' - ya estás en modo privilegiado
    - Termina secuencias de configuración con 'end' para volver a modo privilegiado
    - Usa 'write memory' o 'copy running-config startup-config' para guardar cambios

    Permite conectar a cualquier dispositivo vía SSH. Si 'commands' es None o vacío, solo verifica si se puede establecer la conexión.
    Soporta múltiples comandos para configuraciones completas (crear usuarios, cambiar protocolos de enrutamiento, etc.).
    """
    try:
        # 🔍 DEBUG: Verificar qué parámetros están llegando
        logger.info(f"🔍 PARÁMETROS RECIBIDOS:")
        logger.info(f"  - parameters.host = {parameters.host!r}")
        logger.info(f"  - parameters.username = {parameters.username!r}")
        logger.info(f"  - parameters.password = {'***' if parameters.password else None}")
        logger.info(f"  - parameters.port = {parameters.port}")
        commands_count = 0
        if isinstance(parameters.commands, str):
            commands_count = len([line for line in parameters.commands.splitlines() if line.strip()])
        elif parameters.commands:
            commands_count = len(parameters.commands)
        logger.info(f"  - parameters.commands count = {commands_count}")
        logger.info(f"Conectando a {parameters.host}:{parameters.port} con usuario {parameters.username}")
        client = paramiko.SSHClient()
        client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        client.connect(
            parameters.host,
            username=parameters.username,
            password=parameters.password,
            port=parameters.port,
            timeout=10,
            look_for_keys=False,
            allow_agent=False
        )
        logger.info(f"✅ Conexión SSH exitosa a {parameters.host}:{parameters.port}")
        
        # Normalizar comandos si vienen como string con saltos de línea
        normalized_commands = parameters.commands
        if isinstance(normalized_commands, str):
            normalized_commands = [
                line.strip() for line in normalized_commands.splitlines()
                if line and line.strip()
            ]

        # Verificar si hay comandos válidos
        if normalized_commands and len(normalized_commands) > 0:
            outputs = []
            
            import time
            import re
            
            # Timestamp de inicio
            start_time = time.time()
            logger.info(f"⏱️ Inicio de sesión SSH: {time.strftime('%H:%M:%S')}")
            
            try:
                # Abrir una sesión interactiva (shell)
                transport = client.get_transport()
                channel = transport.open_session()
                channel.invoke_shell()
                channel.settimeout(1.0)  # timeout corto y lectura repetida
                
                # Abrir archivo de log para depuración
                ssh_logfile = open("debug_ssh_session.log", "w", encoding="utf-8")
                logger.debug("📝 Log SSH guardándose en debug_ssh_session.log")
                
                time.sleep(0.3)
                
                def clean_ansi(s: str) -> str:
                    s = re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", s)
                    s = re.sub(r"\x1b]0;[^\x07]*\x07", "", s)
                    return s
                
                def read_until_prompt(max_total_time=20.0) -> str:
                    """Lee datos del canal hasta detectar prompt o silencio prolongado.
                    Maneja paginación enviando espacio cuando aparece '--More--'."""
                    buf = ""
                    start = time.time()
                    quiet_ticks = 0
                    while time.time() - start < max_total_time:
                        try:
                            if channel.recv_ready():
                                chunk = channel.recv(4096)
                                if not chunk:
                                    quiet_ticks += 1
                                    time.sleep(0.1)
                                    continue
                                text = chunk.decode("utf-8", errors="ignore")
                                buf += text
                                # Escribir al log
                                ssh_logfile.write(text)
                                ssh_logfile.flush()
                                # Paginación Cisco
                                if "--More--" in text:
                                    channel.send(" ")
                                    time.sleep(0.05)
                                quiet_ticks = 0
                            else:
                                quiet_ticks += 1
                                time.sleep(0.15)
                        except socket.timeout:
                            quiet_ticks += 1
                            time.sleep(0.15)
                        except Exception as e:
                            logger.debug(f"recv error: {e}")
                            break
                        # Heurística de fin: silencio suficiente y prompt al final
                        if quiet_ticks >= 10:
                            # Buscar prompt típico Cisco
                            if re.search(r"(?m)[^\n]*\((config[^)]*)\)#\s*$", buf) or \
                               re.search(r"(?m)[^\n]*#\s*$", buf) or \
                               re.search(r"(?m)[^\n]*>\s*$", buf):
                                break
                    return clean_ansi(buf)
                
                # Leer el prompt inicial (no crítico)
                _ = read_until_prompt(max_total_time=3.0)
                
                # Desactivar paginación para 'show' (seguro en Cisco)
                try:
                    channel.send("terminal length 0\n")
                    _ = read_until_prompt(max_total_time=2.0)
                except Exception:
                    pass
                
                # Filtrar comandos vacíos/comentarios antes de enviar
                effective_commands = [
                    cmd for cmd in normalized_commands 
                    if cmd and cmd.strip() and not cmd.strip().startswith("!")
                ]
                logger.info(f"📋 Total comandos: {len(normalized_commands)}, Efectivos: {len(effective_commands)} (filtrados {len(normalized_commands) - len(effective_commands)} comentarios)")
                
                # Enviar cada comando
                for i, cmd in enumerate(effective_commands):
                    cmd_start = time.time()
                    if not cmd or not cmd.strip():
                        continue
                    logger.info(f"📤 [{i+1}/{len(effective_commands)}] Enviando: {cmd[:50]}...")
                    ssh_logfile.write(f"\n>>> COMANDO {i+1}: {cmd}\n")
                    ssh_logfile.flush()
                    channel.send(cmd + "\n")
                    # Tiempo de lectura optimizado por tipo de comando
                    cmd_lower = cmd.strip().lower()
                    if cmd_lower.startswith("show "):
                        per_cmd_timeout = 60.0  # Comandos show pueden tener salidas largas
                    elif cmd_lower in ("exit", "end"):
                        per_cmd_timeout = 1.0  # Comandos de salida son instantáneos
                    elif cmd_lower.startswith(("interface ", "router ", "line ")):
                        per_cmd_timeout = 2.0  # Entrar a modos de configuración es rápido
                    elif cmd_lower.startswith(("write", "copy ")):
                        per_cmd_timeout = 10.0  # Guardar configuración puede tardar
                    else:
                        per_cmd_timeout = 2.0  # Comandos de configuración normales (reducido de 8s)
                    output = read_until_prompt(max_total_time=per_cmd_timeout)
                    # Filtrar eco del comando y banners
                    filtered = []
                    for line in output.splitlines():
                        if line.strip() == cmd.strip():
                            continue
                        if line.strip().startswith("Escape character is"):
                            continue
                        filtered.append(line)
                    final_output = "\n".join(filtered).strip()
                    outputs.append({"command": cmd, "output": final_output, "error": None})
                    
                    cmd_elapsed = time.time() - cmd_start
                    logger.info(f"✅ [{i+1}/{len(effective_commands)}] Completado en {cmd_elapsed:.2f}s (timeout: {per_cmd_timeout}s)")
                
                ssh_logfile.write("\n=== SESIÓN SSH COMPLETADA EXITOSAMENTE ===\n")
                ssh_logfile.close()
                channel.close()
                client.close()
                
                total_elapsed = time.time() - start_time
                logger.info(f"⏱️ Tiempo total de ejecución: {total_elapsed:.2f}s")
                
                return {
                    "success": True,
                    "outputs": outputs,
                    "error": None,
                    "message": f"Ejecutados {len(effective_commands)} comando(s) efectivos en {parameters.host}:{parameters.port} (filtrados {len(normalized_commands) - len(effective_commands)} comentarios) - {total_elapsed:.2f}s"
                }
                
            except Exception as e:
                logger.error(f"Error en sesión interactiva: {e}")
                logger.error(traceback.format_exc())
                try:
                    ssh_logfile.write(f"\n=== ERROR EN SESIÓN: {str(e)} ===\n")
                    ssh_logfile.write(traceback.format_exc())
                    ssh_logfile.close()
                except:
                    pass
                try:
                    client.close()
                except:
                    pass
                return {
                    "success": False,
                    "outputs": [],
                    "error": f"Error en sesión interactiva: {str(e)}"
                }
        else:
            # Solo verificar conexión
            client.close()
            return {
                "success": True,
                "output": None,
                "error": None,
                "message": f"Conexión SSH establecida exitosamente en {parameters.host}:{parameters.port}"
            }
        
    except paramiko.ssh_exception.AuthenticationException as e:
        error_msg = "Autenticación fallida: credenciales incorrectas o no permitidas"
        logger.error(f"❌ Error de autenticación SSH a {parameters.host}:{parameters.port}: {str(e)}")
        return {
            "success": False,
            "outputs": [],
            "error": error_msg
        }
    except paramiko.ssh_exception.NoValidConnectionsError as e:
        error_msg = f"No se puede conectar a {parameters.host}:{parameters.port}. ¿El host está activo?"
        logger.error(f"❌ {error_msg}: {str(e)}")
        return {
            "success": False,
            "outputs": [],
            "error": error_msg
        }
    except paramiko.ssh_exception.SSHException as e:
        error_msg = f"Error SSH: {str(e) if str(e) else 'Error desconocido en SSH'}"
        logger.error(f"❌ {error_msg}")
        return {
            "success": False,
            "outputs": [],
            "error": error_msg
        }
    except ConnectionRefusedError as e:
        error_msg = f"Conexión rechazada en {parameters.host}:{parameters.port}. ¿SSH está activo?"
        logger.error(f"❌ {error_msg}")
        return {
            "success": False,
            "outputs": [],
            "error": error_msg
        }
    except TimeoutError as e:
        error_msg = f"Timeout: la conexión a {parameters.host}:{parameters.port} tardó demasiado"
        logger.error(f"❌ {error_msg}")
        return {
            "success": False,
            "outputs": [],
            "error": error_msg
        }
    except OSError as e:
        error_msg = f"Error del sistema: {str(e) if str(e) else 'Error desconocido'}"
        logger.error(f"❌ {error_msg}")
        return {
            "success": False,
            "outputs": [],
            "error": error_msg
        }
    except Exception as e:
        error_msg = f"{type(e).__name__}: {str(e) if str(e) else 'Sin detalles de error'}"
        logger.error(f"❌ Error inesperado: {error_msg}")
        logger.error(traceback.format_exc())
        return {
            "success": False,
            "outputs": [],
            "error": error_msg
        }


@mcp.tool(title="Ejecutar Comando Telnet")
async def execute_telnet_command(parameters: TelnetCommandParams) -> dict:
    """Ejecuta comandos Telnet en cualquier dispositivo usando pexpect con patrones de prompt configurables.

    IMPORTANTE - MODO INICIAL EN ROUTERS CISCO VÍA TELNET:
    - La conexión Telnet puede iniciar en MODO USUARIO (>), a diferencia de SSH que inicia en modo privilegiado (#)
    - Si necesitas ejecutar comandos privilegiados o de configuración, DEBES usar 'enable' primero
    - Puede requerir contraseña de enable (si está configurada) - el sistema esperará la contraseña automáticamente

    Soporta detección automática de dispositivos (Cisco, VPCS, Linux) con patrones de prompt configurables."""
    ip = parameters.host
    port = parameters.port
    commands = parameters.commands or []
    if isinstance(commands, str):
        commands = [
            line.strip() for line in commands.splitlines()
            if line and line.strip()
        ]
    commands = list(commands)

    def run_pexpect():
        child = None
        try:
            logger.debug(f"Conectando a {ip}:{port}... (SO: {'Windows' if IS_WINDOWS else 'Linux'})")
            
            # Crear spawn según el sistema operativo
            if IS_WINDOWS:
                if USE_POPEN:
                    # Windows sin wexpect: usar PopenSpawn
                    child = PopenSpawn(
                        f"telnet {ip} {port}",
                        encoding="utf-8",
                        timeout=30
                    )
                else:
                    # Windows con wexpect
                    child = pexpect_module.spawn(
                        f"telnet {ip} {port}",
                        encoding="utf-8",
                        timeout=30
                    )
            else:
                # Linux/Unix: usar pexpect normal
                child = pexpect_module.spawn(
                    f"telnet {ip} {port}",
                    encoding="utf-8",
                    timeout=30
                )
            
            child.logfile = open("debug_telnet_pexpect.log", "w")

            # 1. Esperar conexión
            child.expect(r"Escape character is '\^\]'.", timeout=15)
            logger.debug("✅ Conexión Telnet establecida")

            # 2. DETECCIÓN CON PATRONES CONFIGURABLES
            device_name = "Device"  # Default
            current_mode = "unknown"
            all_data = ""
            
            # DEFINIR PATRONES SEGÚN EL TIPO DE DISPOSITIVO
            def get_patterns(device_name, device_type, custom_patterns=None):
                if device_type == "custom" and custom_patterns:
                    # Usar patrones personalizados
                    return [(pattern, "ready") for pattern in custom_patterns]
                elif device_type == "vpcs":
                    # Patrones para VPCS
                    return [
                        (r"VPCS>", "ready"),
                        (f"{device_name}>", "ready") if device_name != "Device" else (r"PC\d+>", "ready")
                    ]
                elif device_type == "linux":
                    # Patrones para Linux
                    return [
                        (r".*@.*:.*\$", "user"),
                        (r".*@.*:.*#", "root"),
                        (r"root@.*:.*#", "root")
                    ]
                elif device_type == "cisco_router":
                    # Patrones para Cisco (original)
                    return [
                        (f"{device_name}\\(config[^)]*\\)#", "config"),
                        (f"{device_name}#", "privileged"),
                        (f"{device_name}>", "user"),
                        (r"Router\(config[^)]*\)#", "config"),
                        (r"Router#", "privileged"),
                        (r"Router>", "user")
                    ]
                else:  # device_type == "auto"
                    # Auto-detección: combinar todos los patrones
                    return [
                        # Cisco Router patterns
                        (f"{device_name}\\(config[^)]*\\)#", "config"),
                        (f"{device_name}#", "privileged"), 
                        (f"{device_name}>", "user"),
                        (r"Router\(config[^)]*\)#", "config"),
                        (r"Router#", "privileged"),
                        (r"Router>", "user"),
                        # VPCS patterns
                        (r"VPCS>", "ready"),
                        (r"PC\d+>", "ready"),
                        # Linux patterns
                        (r".*@.*:.*\$", "user"),
                        (r".*@.*:.*#", "root")
                    ]
            
            logger.debug(f"🔍 Detectando dispositivo tipo: {parameters.device_type}")
            
            # PRIMERA FASE: Lectura inicial
            start_time = time.time()
            initial_timeout = min(5, parameters.initial_wait_timeout)
            
            while time.time() - start_time < initial_timeout:
                try:
                    chunk = child.read_nonblocking(size=2048, timeout=1)
                    if chunk:
                        all_data += chunk
                        logger.debug(f"📥 Inicial: {repr(chunk)}")
                        
                        # Detectar nombre del dispositivo del título ANSI
                        title_match = re.search(r"\x1b]0;([A-Za-z0-9\-_]+)\x07", all_data)
                        if title_match:
                            device_name = title_match.group(1)
                            logger.debug(f"🎯 Dispositivo: {device_name}")
                        
                        # Buscar prompts inmediatos
                        patterns = get_patterns(device_name, parameters.device_type, parameters.custom_prompt_patterns)
                        for pattern, mode in patterns:
                            if re.search(pattern + r"\s*$", all_data, re.MULTILINE):
                                current_mode = mode
                                logger.debug(f"✅ Prompt inmediato: {pattern} -> {mode}")
                                break
                        
                        if current_mode != "unknown":
                            break
                            
                        # Manejar diálogo inicial de Cisco
                        if "Would you like to enter" in chunk:
                            logger.debug("❓ Diálogo Cisco inicial, enviando 'no'")
                            child.sendline("no")
                            time.sleep(2)
                            
                except Exception as e:
                    # Manejar TIMEOUT de forma compatible
                    if "TIMEOUT" in str(type(e).__name__):
                        continue
                    logger.debug(f"Error en lectura inicial: {e}")
                    break

            # SEGUNDA FASE: Activación si es necesario
            if current_mode == "unknown":
                logger.debug(f"⏳ Dispositivo {device_name} necesita activación...")
                
                activation_attempts = 3
                extended_timeout = parameters.router_ready_timeout if parameters.router_ready_timeout > 30 else 60
                
                for attempt in range(activation_attempts):
                    logger.debug(f"🔄 Intento {attempt + 1}/{activation_attempts}: Activando prompt...")
                    
                    # Enviar Enter
                    child.send("\r\n")
                    
                    wait_time = extended_timeout if attempt == 0 else 10
                    logger.debug(f"⏰ Esperando {wait_time}s...")
                    
                    # Leer con paciencia
                    attempt_start = time.time()
                    attempt_data = ""
                    
                    while time.time() - attempt_start < wait_time and current_mode == "unknown":
                        try:
                            chunk = child.read_nonblocking(size=2048, timeout=2)
                            if chunk:
                                attempt_data += chunk
                                all_data += chunk
                                logger.debug(f"📥 Intento {attempt + 1}: {repr(chunk[:100])}")
                                
                                # Usar patrones actualizados
                                patterns = get_patterns(device_name, parameters.device_type, parameters.custom_prompt_patterns)
                                for pattern, mode in patterns:
                                    if (re.search(pattern + r"\s*$", chunk, re.MULTILINE) or 
                                        re.search(pattern + r"\s*$", attempt_data, re.MULTILINE)):
                                        current_mode = mode
                                        logger.debug(f"✅ Prompt activado (intento {attempt + 1}): {pattern} -> {mode}")
                                        break
                                
                                if current_mode != "unknown":
                                    break
                                    
                        except Exception as e:
                            # Manejar TIMEOUT de forma compatible
                            if "TIMEOUT" in str(type(e).__name__):
                                continue
                            logger.debug(f"Error en intento {attempt + 1}: {e}")
                            break
                    
                    if current_mode != "unknown":
                        break
                        
                    logger.debug(f"❌ Intento {attempt + 1} falló. Datos: {repr(attempt_data[-100:])}")

            # 3. Verificar resultado final
            if current_mode == "unknown":
                safe_close(child)
                return {
                    "success": False,
                    "outputs": [],
                    "error": f"Dispositivo {device_name} no respondió con ningún patrón reconocido. Tipo: {parameters.device_type}. Últimos datos: {repr(all_data[-200:])}"
                }

            logger.debug(f"✅ Dispositivo {device_name} listo en modo: {current_mode}")

            # 4. Solo verificar conexión
            if not commands:
                child.sendline("exit" if parameters.device_type != "vpcs" else "quit")
                safe_close(child)
                return {
                    "success": True,
                    "output": f"Conexión exitosa con {device_name} (tipo: {parameters.device_type}, modo: {current_mode})",
                    "message": f"Dispositivo: {device_name}, Tipo: {parameters.device_type}, Modo: {current_mode}"
                }

            # 5. EJECUTAR COMANDOS CON PATRONES FLEXIBLES
            outputs = []
            
            # Crear patrones para detectar final de comando
            patterns = get_patterns(device_name, parameters.device_type, parameters.custom_prompt_patterns)
            end_patterns = [pattern for pattern, _ in patterns]

            for i, cmd in enumerate(commands):
                if not cmd.strip():
                    continue

                logger.debug(f"📤 Comando {i+1}/{len(commands)}: {cmd}")
                child.sendline(cmd)

                output = ""
                start = time.time()
                command_timeout = max(parameters.response_read_timeout, 5)
                
                while time.time() - start < command_timeout:
                    try:
                        chunk = child.read_nonblocking(size=2048, timeout=2)
                        if chunk:
                            output += chunk
                            
                            if "--More--" in chunk:
                                child.send(" ")
                                continue
                            
                            # Buscar prompt de finalización
                            prompt_found = False
                            for pattern in end_patterns:
                                if re.search(pattern + r"\s*$", output, re.MULTILINE):
                                    prompt_found = True
                                    break
                            
                            if prompt_found:
                                break
                                
                    except Exception as e:
                        # Manejar TIMEOUT de forma compatible
                        if "TIMEOUT" in str(type(e).__name__):
                            break
                        logger.debug(f"Error comando: {e}")
                        break

                # Limpiar salida
                clean_output = re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", output)
                clean_output = re.sub(r"\x1b]0;[^\x07]*\x07", "", clean_output)
                
                lines = [l.strip() for l in clean_output.splitlines() if l.strip()]
                filtered_lines = []
                
                for line in lines:
                    if (line != cmd.strip() and 
                        not any(re.match(p, line) for p in end_patterns) and
                        "--More--" not in line and
                        len(line) > 1):
                        filtered_lines.append(line)
                
                final_output = "\n".join(filtered_lines).strip()
                outputs.append({"command": cmd, "output": final_output})
                
                if i < len(commands) - 1:
                    time.sleep(parameters.inter_command_delay)

            # Comando de salida apropiado según el tipo
            exit_cmd = "quit" if parameters.device_type == "vpcs" else "exit"
            child.sendline(exit_cmd)
            safe_close(child)

            return {
                "success": True,
                "outputs": outputs,
                "error": None,
                "message": f"Ejecutados {len(outputs)} comandos en {device_name} (tipo: {parameters.device_type}, modo: {current_mode})"
            }

        except Exception as e:
            logger.error(f"❌ Error: {e}\n{traceback.format_exc()}")
            if child:
                safe_close(child)
            return {"success": False, "outputs": [], "error": str(e)}

    try:
        return await asyncio.to_thread(run_pexpect)
    except Exception as e:
        return {"success": False, "outputs": [], "error": str(e)}



# --- Helpers ---
def safe_close(child):
    """Cierra el proceso de manera segura (compatible con pexpect, wexpect y PopenSpawn)"""
    try:
        if hasattr(child, 'close'):
            child.close()
        elif hasattr(child, 'wait'):
            child.wait()
    except:
        pass


def read_all(child, timeout=1.0):
    """Lee todo lo disponible sin bloquear."""
    output = ""
    end = time.time() + timeout
    while time.time() < end:
        try:
            chunk = child.read_nonblocking(size=4096, timeout=0.2)
            if not chunk:
                break
            output += chunk
        except Exception:
            break
    return output


def clean(text: str) -> str:
    text = re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", text)       # ANSI
    text = re.sub(r"\]\d+;[^\x07]*\x07", "", text)          # ESC]0;R1
    return text


@mcp.tool(title="Listar Laboratorios EVE-NG")
def list_eve_labs(parameters: EveNG) -> dict:
    """Lista todos los laboratorios creados en EVE-NG (activos o no).

    Usa SSH para conectar a la VM de EVE-NG y listar los archivos .unl en la ruta especificada
    (por defecto: /opt/unetlab/labs/*.unl o configurable vía parámetros).
    """
    # Ajustar el comando para listar archivos .unl
    if parameters.labs_path.endswith('/'):
        command = f"ls -1 {parameters.labs_path}*.unl 2>/dev/null"
    else:
        command = f"ls -1 {parameters.labs_path} 2>/dev/null"
    
    ssh_params = SSHCommandParams(
        host=parameters.host,
        username=parameters.username,
        password=parameters.password,
        port=parameters.port,
        commands=[command]
    )
    
    result = execute_ssh_command(ssh_params)
    
    if not result["success"]:
        return {
            "success": False,
            "labs": [],
            "error": result["error"]
        }
    
    outputs = result.get("outputs", [])
    if not outputs:
        return {
            "success": False,
            "labs": [],
            "error": "No se obtuvieron resultados del comando SSH"
        }
    
    output = outputs[0].get("output", "") if outputs else ""
    if not output:
        return {
            "success": False,
            "labs": [],
            "error": "No se encontraron laboratorios. Asegúrate de que existan laboratorios creados en EVE-NG."
        }
    
    labs = []
    for lab_path in output.split('\n'):
        if lab_path.strip() and lab_path.endswith('.unl'):
            lab_name = lab_path.strip().split('/')[-1].removesuffix(".unl")
            labs.append({
                "name": lab_name,
                "path": lab_path.strip()
            })
    
    return {
        "success": True,
        "labs": labs,
        "total_labs": len(labs),
        "message": f"Se encontraron {len(labs)} laboratorio(s)"
    }


@mcp.tool(title="Listar Nodos Activos EVE-NG")
def list_active_nodes(parameters: EveNG) -> dict:
    """Lista los nodos activos (dispositivos) en un laboratorio específico de EVE-NG.

    Usa SSH para conectar a la VM de EVE-NG, busca el archivo .unl del laboratorio (usando lab_name si se proporciona, o el primero encontrado),
    extrae nombres, tipos y IDs de nodos, asigna puertos activos basados en procesos QEMU/VPCS, y prueba conexiones Telnet/SSH.
    Devuelve una lista de nodos con IP, puerto, tipo y nombre.
    """
    try:
        # Paso 1: Buscar labs activos
        labs_command = "ls -d " + DEFAULT_EVE_TMP_PATH + " 2>/dev/null"
        labs_result = execute_ssh_command(SSHCommandParams(
            host=parameters.host,
            username=parameters.username,
            password=parameters.password,
            port=parameters.port,
            commands=[labs_command]
        ))
        
        if not labs_result["success"] or not labs_result["output"]:
            return {
                "success": False,
                "nodes": [],
                "error": "No se encontraron labs activos en " + DEFAULT_EVE_TMP_PATH + ". Asegúrate de que el lab esté iniciado."
            }
        
        # Paso 2: Buscar archivo .unl (específico por lab_name o el primero)
        find_unl_command = f"find {DEFAULT_UNL_LABS_PATH} -maxdepth 1 -type f -name '*{parameters.lab_name or ''}*.unl' | head -n 1"
        unl_result = execute_ssh_command(SSHCommandParams(
            host=parameters.host,
            username=parameters.username,
            password=parameters.password,
            port=parameters.port,
            commands=[find_unl_command]
        ))
        
        if not unl_result["success"] or not unl_result["output"]:
            return {
                "success": False,
                "nodes": [],
                "error": "No se encontró un archivo .unl. Asegúrate de que el lab esté configurado."
            }
        
        lab_file = unl_result["output"].strip()
        
        # Paso 3: Ejecutar lógica de detección de nodos (adaptada del shell script)
        detect_nodes_command = f"""
lab_file='{lab_file}'
if [ -f "$lab_file" ]; then
    names=$(grep -E '<node.*id="[0-9]+".*name="[^"]+".*type="[^"]+"' "$lab_file" | sed -E 's/.*id="([0-9]+)".*name="([^"]+)".*type="([^"]+)".*/\\1:\\2:\\3/' | sort -n)
else
    echo "Archivo .unl no encontrado"
    exit 1
fi

ports=$(netstat -tuln 2>/dev/null | grep LISTEN | grep ':327[0-9]\\+' | awk '{{print $4}}' | sed 's/.*://' | sort -n)

qemu_ports=$ports
assigned_qemu_ids=''

echo "$names" | while IFS=: read id name type_from_unl; do
    if [ "$type_from_unl" = 'qemu' ]; then
        if echo "$assigned_qemu_ids" | grep -q "^$id$"; then
            continue
        fi
        process=$(ps aux | grep -E "qemu.*-D $id" | grep -v grep | head -n 1)
        if [ -z "$process" ]; then
            continue
        fi
        type='router'
        used_ports=$(ps aux | grep vpcs | grep -v grep | awk '/-p [0-9]+/ {{for (i=1; i<=NF; i++) if ($i=="-p") print $(i+1)}}' | sort -u)
        available_ports=$qemu_ports
        for used_port in $used_ports; do
            available_ports=$(echo "$available_ports" | grep -v "^$used_port$")
        done
        available_ports=$(echo "$available_ports" | sort -n)
        port=$(echo "$available_ports" | head -n 1)
        if [ ! -z "$port" ]; then
            assigned_qemu_ids="$assigned_qemu_ids $id"
            qemu_ports=$(echo "$qemu_ports" | grep -v "^$port$")
            echo "$name:$type:$port"
        fi
    elif [ "$type_from_unl" = 'vpcs' ]; then
        process=$(ps aux | grep -E "vpcs.*-m $id" | grep -v grep | head -n 1)
        if [ -z "$process" ]; then
            continue
        fi
        type='PC'
        port=$(echo "$process" | awk '/-p [0-9]+/ {{for (i=1; i<=NF; i++) if ($i=="-p") print $(i+1)}}' | head -n 1 || true)
        if [ ! -z "$port" ]; then
            echo "$name:$type:$port"
        fi
    fi
done | sort -u
"""
        detect_result = execute_ssh_command(SSHCommandParams(
            host=parameters.host,
            username=parameters.username,
            password=parameters.password,
            port=parameters.port,
            commands=[detect_nodes_command]
        ))
        
        if not detect_result["success"] or not detect_result["output"]:
            return {
                "success": False,
                "nodes": [],
                "error": "No se encontraron nodos activos."
            }
        
        # Parsear nodos
        nodes_output = detect_result["output"].strip()
        nodes = []
        for line in nodes_output.split('\n'):
            if ':' in line:
                parts = line.split(':')
                if len(parts) >= 3:
                    name, node_type, port = parts[0], parts[1], parts[2]
                    nodes.append({
                        "ip": parameters.host,
                        "port": int(port.strip()),
                        "type": node_type.strip(),
                        "name": name.strip()
                    })
    
        
        return {
            "success": True,
            "lab_file": lab_file,
            "nodes": nodes,
            "total_nodes": len(nodes),
            "message": f"Se encontraron {len(nodes)} nodo(s) activo(s) en el laboratorio"
        }
        
    except Exception as e:
        return {
            "success": False,
            "nodes": [],
            "error": f"Error listando nodos: {str(e)}"
        }

if __name__ == "__main__":
    print("Registrando herramientas:")
    print("- Ejecutar Comando SSH")
    print("- Ejecutar Comando Telnet")
    print("- Listar Laboratorios EVE-NG")

    mode = os.getenv("MCP_MODE", "sse")

    if mode == "stdio":
        # 🟢 VS Code MCP (stdio) - modo por defecto
        mcp.run()
    else:
        # 🔵 TCP (LangGraph, Docker) - servidor HTTP con SSE
        from mcp.server.sse import SseServerTransport
        from starlette.applications import Starlette
        from starlette.routing import Route
        from starlette.responses import Response
        import uvicorn
        
        sse = SseServerTransport("/messages")
        host = os.getenv("MCP_HOST", "0.0.0.0")
        port = int(os.getenv("MCP_PORT", "9001"))
        
        # Middleware personalizado para manejar SSE y mensajes
        class MCPServerMiddleware:
            def __init__(self, sse_transport):
                self.sse = sse_transport
            
            async def __call__(self, scope, receive, send):
                if scope["type"] != "http":
                    return
                
                path = scope["path"]
                method = scope["method"]
                
                # Manejar GET /sse - Establecer conexión SSE
                if path == "/sse" and method == "GET":
                    async with self.sse.connect_sse(scope, receive, send) as streams:
                        await mcp._mcp_server.run(
                            streams[0],
                            streams[1],
                            mcp._mcp_server.create_initialization_options()
                        )
                    return
                
                # Manejar POST /messages - Enviar mensajes a través de SSE
                elif path.startswith("/messages") and method == "POST":
                    await self.sse.handle_post_message(scope, receive, send)
                    return
                
                # Ruta no encontrada
                else:
                    await send({
                        "type": "http.response.start",
                        "status": 404,
                        "headers": [[b"content-type", b"text/plain"]],
                    })
                    await send({
                        "type": "http.response.body",
                        "body": b"Not Found",
                    })
        
        app = MCPServerMiddleware(sse)
        
        print(f"🌐 Servidor MCP SSE: http://{host}:{port}/sse")
        print(f"📬 Endpoint de mensajes: http://{host}:{port}/messages")
        uvicorn.run(app, host=host, port=port)
