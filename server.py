
import os
import platform
import logging
import time
import re
import traceback
import paramiko
import asyncio
from typing import List, Optional
from mcp.server.fastmcp import FastMCP
from pydantic import BaseModel, Field
from dotenv import load_dotenv

# Configurar logging para depuración (debe ir antes de usar logger)
logging.basicConfig(level=logging.DEBUG)
logger = logging.getLogger(__name__)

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
    """Parámetros para ejecutar un comando SSH en cualquier dispositivo"""
    ip: str = Field(default=EVE_IP, description="Dirección IP del dispositivo (por defecto: EVE_IP de .env)")
    username: str = Field(default=EVE_VM_USER, description="Usuario para la conexión SSH (por defecto: EVE_VM_USER de .env)")
    password: str = Field(default=EVE_VM_PASSWORD, description="Contraseña para la conexión SSH (por defecto: EVE_VM_PASSWORD de .env)")
    port: int = Field(default=22, description="Puerto SSH (por defecto: 22)")
    command: str | None = Field(default=None, description="Comando a ejecutar (opcional; si no se proporciona, solo verifica la conexión)")


class TelnetCommandParams(BaseModel):
    """Parámetros para ejecutar comandos Telnet en cualquier dispositivo"""
    ip: str = Field(default="192.168.56.101", description="Dirección IP del dispositivo (por defecto: EVE_IP de .env)")
    port: int = Field(..., description="Puerto Telnet (requerido, e.g., 32771 para dispositivos en EVE-NG)")
    commands: Optional[List[str]] = Field(default=None, description="Lista de comandos a ejecutar (opcional; si no se proporciona, solo verifica la conexión)")
    timeout: int = Field(default=25, description="Timeout en segundos para operaciones de lectura/escritura")
    connect_timeout: int = Field(default=25, description="Timeout en segundos para establecer la conexión")
    response_read_timeout: int = Field(default=10, description="Tiempo total en segundos para leer la respuesta de cada comando (ajustable para salidas largas)")
    
    # NUEVOS PARÁMETROS PARA FLEXIBILIDAD
    initial_wait_timeout: int = Field(default=15, description="Tiempo de espera inicial para detectar el estado del router (5-70 segundos)")
    router_ready_timeout: int = Field(default=45, description="Tiempo máximo para que router lento esté listo (para routers que se inician)")
    adaptive_detection: bool = Field(default=True, description="Detectar automáticamente el estado actual del router")
    inter_command_delay: float = Field(default=1.0, description="Pausa en segundos entre comandos para evitar mezclas")
    
    # PATRONES PERSONALIZABLES POR EL LLM
    device_type: str = Field(default="auto", description="Tipo de dispositivo: 'auto' (detectar automáticamente), 'cisco_router', 'vpcs', 'linux', o 'custom'")
    custom_prompt_patterns: Optional[List[str]] = Field(default=None, description="Patrones de prompt personalizados en formato regex. Ej: ['VPCS>', 'PC\\d+>', 'ubuntu@.*:.*\\$']. Solo se usa si device_type='custom'")
    prompt_end_indicator: str = Field(default="#>$", description="Caracteres que indican final de prompt. Por defecto '#>$' para routers Cisco. Use '>' para VPCS, '$#>' para Linux")


class EveNG(BaseModel):
    """Modelo para una máquina virtual en EVE-NG"""
    ip: str = Field(default=EVE_IP, description="Dirección IP de la VM de EVE-NG (por defecto: EVE_IP de .env)")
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

@mcp.tool(title="Ejecutar Comando SSH")
def execute_ssh_command(parameters: SSHCommandParams) -> dict:
    """Ejecuta un comando SSH en un dispositivo remoto (EVE-NG VM, router, etc.) o verifica conexión si no hay comando.

    Permite conectar a cualquier dispositivo vía SSH. Si 'command' es None, solo verifica si se puede establecer la conexión.
    """
    try:
        client = paramiko.SSHClient()
        client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        client.connect(
            parameters.ip,
            username=parameters.username,
            password=parameters.password,
            port=parameters.port,
            timeout=10,
            look_for_keys=False,
            allow_agent=False
        )
        
        if parameters.command is not None:
            stdin, stdout, stderr = client.exec_command(parameters.command)
            output = stdout.read().decode().strip()
            error = stderr.read().decode().strip()
            client.close()
            return {
                "success": not error,
                "output": output,
                "error": error if error else None,
                "message": f"Comando '{parameters.command}' ejecutado en {parameters.ip}:{parameters.port}"
            }
        else:
            client.close()
            return {
                "success": True,
                "output": None,
                "error": None,
                "message": f"Conexión SSH establecida exitosamente en {parameters.ip}:{parameters.port}"
            }
        
    except Exception as e:
        return {
            "success": False,
            "output": None,
            "error": f"Error en conexión/comando SSH: {str(e)}"
        }


@mcp.tool(title="Ejecutar Comando Telnet")
async def execute_telnet_command(parameters: TelnetCommandParams) -> dict:
    """Ejecuta comandos Telnet en cualquier dispositivo usando pexpect con patrones de prompt configurables."""
    ip = parameters.ip
    port = parameters.port
    commands: List[str] = parameters.commands or []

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
                child.close()
                return {
                    "success": False,
                    "outputs": [],
                    "error": f"Dispositivo {device_name} no respondió con ningún patrón reconocido. Tipo: {parameters.device_type}. Últimos datos: {repr(all_data[-200:])}"
                }

            logger.debug(f"✅ Dispositivo {device_name} listo en modo: {current_mode}")

            # 4. Solo verificar conexión
            if not commands:
                child.sendline("exit" if parameters.device_type != "vpcs" else "quit")
                child.close()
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
            child.close()

            return {
                "success": True,
                "outputs": outputs,
                "error": None,
                "message": f"Ejecutados {len(outputs)} comandos en {device_name} (tipo: {parameters.device_type}, modo: {current_mode})"
            }

        except Exception as e:
            logger.error(f"❌ Error: {e}\n{traceback.format_exc()}")
            if child:
                child.close()
            return {"success": False, "outputs": [], "error": str(e)}

    try:
        return await asyncio.to_thread(run_pexpect)
    except Exception as e:
        return {"success": False, "outputs": [], "error": str(e)}



# --- Helpers ---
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
        ip=parameters.ip,
        username=parameters.username,
        password=parameters.password,
        port=parameters.port,
        command=command
    )
    
    result = execute_ssh_command(ssh_params)
    
    if not result["success"]:
        return {
            "success": False,
            "labs": [],
            "error": result["error"]
        }
    
    output = result["output"]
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
            ip=parameters.ip,
            username=parameters.username,
            password=parameters.password,
            port=parameters.port,
            command=labs_command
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
            ip=parameters.ip,
            username=parameters.username,
            password=parameters.password,
            port=parameters.port,
            command=find_unl_command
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
            ip=parameters.ip,
            username=parameters.username,
            password=parameters.password,
            port=parameters.port,
            command=detect_nodes_command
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
                name, node_type, port = line.split(':')
                nodes.append({
                    "ip": parameters.ip,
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
    mcp.run()