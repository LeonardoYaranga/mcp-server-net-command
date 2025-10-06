import os
import telnetlib3
from mcp.server.fastmcp import FastMCP
from pydantic import BaseModel, Field
from dotenv import load_dotenv
import paramiko
import asyncio
import logging
import traceback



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

# Configurar logging para depuración
logging.basicConfig(level=logging.DEBUG)
logger = logging.getLogger(__name__)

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
    ip: str = Field(default=EVE_IP, description="Dirección IP del dispositivo (por defecto: EVE_IP de .env)")
    port: int = Field(..., description="Puerto Telnet (requerido, e.g., 32769 para dispositivos en EVE-NG)")
    commands: list[str] | None = Field(default=None, description="Lista de comandos a ejecutar, incluyendo contraseñas si es necesario (opcional; si no se proporciona, solo verifica la conexión)")
    timeout: int = Field(default=3, description="Timeout en segundos para operaciones de lectura/escritura")
    connect_timeout: int = Field(default=5, description="Timeout en segundos para establecer la conexión")
    passwords: dict[str, str] | None = Field(default=None, description="Diccionario con contraseñas, e.g., {'console': 'cisco123', 'enable': 'cisco'} (opcional)")
    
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
    """Ejecuta comandos Telnet en un dispositivo remoto (EVE-NG node, router, etc.) o verifica conexión si no hay comandos.

    Permite conectar a cualquier dispositivo vía Telnet. Si 'commands' es None, solo verifica si se puede establecer la conexión.
    Útil para dispositivos como vIOS en EVE-NG (e.g., telnet 192.168.56.101 32769).
    """
    logger.debug(f"Iniciando conexión Telnet a {parameters.ip}:{parameters.port}")
    try:
        # Conectar con timeout
        reader, writer = await asyncio.wait_for(
            telnetlib3.open_connection(parameters.ip, parameters.port),
            timeout=parameters.connect_timeout
        )
        logger.debug("Conexión establecida")
        
        # Esperar un momento para asegurar que la negociación Telnet esté completa
        await asyncio.sleep(1.5)  # Reducido a 1.5s
        
        # Enviar \r\n inicial para activar el banner
        try:
            writer.write("\r\n")
            logger.debug("Enviado \\r\\n inicial")
        except Exception as e:
            logger.error(f"Error al enviar \\r\\n inicial: {str(e)}\nTraceback: {traceback.format_exc()}")
            writer.close()
            return {
                "success": False,
                "outputs": [],
                "error": f"Error al enviar datos iniciales: {str(e)}"
            }
        
        # Leer datos iniciales para consumir el banner o contraseña
        try:
            initial_data = await asyncio.wait_for(reader.read(1024), timeout=parameters.timeout)
            if initial_data is None:
                logger.debug("No se recibieron datos iniciales (None), continuando")
                initial_data_str = ""
            elif isinstance(initial_data, str):
                logger.debug(f"Datos iniciales recibidos (str): {initial_data[:100]}...")
                initial_data_str = initial_data.strip()
            else:
                logger.debug(f"Datos iniciales recibidos (bytes): {initial_data.decode('utf-8', errors='ignore')[:100]}...")
                initial_data_str = initial_data.decode('utf-8', errors='ignore').strip()
            
            # Manejar contraseña de consola si se detecta
            if parameters.passwords and 'console' in parameters.passwords and 'Password:' in initial_data_str:
                logger.debug(f"Enviando contraseña de consola: {parameters.passwords['console']}")
                writer.write(f"{parameters.passwords['console']}\r\n")
                initial_data = await asyncio.wait_for(reader.read(1024), timeout=parameters.timeout)
                initial_data_str = initial_data if isinstance(initial_data, str) else initial_data.decode('utf-8', errors='ignore').strip()
                logger.debug(f"Respuesta tras contraseña de consola: {initial_data_str[:100]}...")
        except asyncio.TimeoutError:
            logger.debug("Timeout al leer datos iniciales, continuando")
            initial_data_str = ""
        except Exception as e:
            logger.error(f"Error al leer datos iniciales: {str(e)}\nTraceback: {traceback.format_exc()}")
            initial_data_str = ""
        
        if parameters.commands is None:
            # Solo verificar conexión: intentar leer una línea
            try:
                initial_output = await asyncio.wait_for(reader.readline(), timeout=parameters.timeout)
                if isinstance(initial_output, str):
                    logger.debug(f"Salida de verificación (str): {initial_output[:100]}...")
                    initial_output = initial_output.strip()
                else:
                    logger.debug(f"Salida de verificación (bytes): {initial_output.decode('utf-8', errors='ignore')[:100]}...")
                    initial_output = initial_output.decode('utf-8', errors='ignore').strip()
            except asyncio.TimeoutError:
                initial_output = ""
                logger.debug("Timeout en readline, asumiendo conexión exitosa")
            writer.close()
            return {
                "success": True,
                "output": initial_output if initial_output else "Conexión establecida",
                "error": None,
                "message": f"Conexión Telnet establecida exitosamente en {parameters.ip}:{parameters.port}"
            }
        
        outputs = []
        for cmd in parameters.commands or []:
            if not isinstance(cmd, str) or not cmd.strip():
                logger.warning(f"Comando no válido: {cmd}")
                continue
            
            logger.debug(f"Enviando comando: {cmd}")
            try:
                writer.write(f"{cmd}\r\n")
            except Exception as e:
                logger.error(f"Error al enviar comando {cmd}: {str(e)}\nTraceback: {traceback.format_exc()}")
                writer.close()
                return {
                    "success": False,
                    "outputs": outputs,
                    "error": f"Error al enviar comando {cmd}: {str(e)}"
                }
            
            # Leer respuesta con prompt genérico o respaldo
            try:
                result = await asyncio.wait_for(
                    reader.readuntil(b'#'),  # Usar prompt genérico
                    timeout=1  # Timeout corto
                )
                if isinstance(result, str):
                    logger.debug(f"Respuesta recibida (str): {result[:100]}...")
                    result_str = result.strip()
                else:
                    logger.debug(f"Respuesta recibida (bytes): {result.decode('utf-8', errors='ignore')[:100]}...")
                    result_str = result.decode('utf-8', errors='ignore').strip()
            except asyncio.TimeoutError:
                logger.debug("Timeout en readuntil, intentando leer datos disponibles")
                result = await asyncio.wait_for(reader.read(8192), timeout=parameters.timeout)
                if result is None:
                    logger.debug("No se recibieron datos (None), usando cadena vacía")
                    result_str = ""
                elif isinstance(result, str):
                    logger.debug(f"Respuesta recibida (str): {result[:100]}...")
                    result_str = result.strip()
                else:
                    logger.debug(f"Respuesta recibida (bytes): {result.decode('utf-8', errors='ignore')[:100]}...")
                    result_str = result.decode('utf-8', errors='ignore').strip()
            
            # Remover eco del comando
            result_str = result_str.replace(cmd, '').strip()
            
            outputs.append({
                "command": cmd,
                "output": result_str
            })
        
        writer.close()
        logger.debug("Conexión cerrada")
        return {
            "success": True,
            "outputs": outputs,
            "error": None,
            "message": f"Ejecutados {len(outputs)} comandos Telnet en {parameters.ip}:{parameters.port}"
        }
        
    except asyncio.TimeoutError:
        logger.error(f"Timeout al conectar\nTraceback: {traceback.format_exc()}")
        return {
            "success": False,
            "outputs": [],
            "error": f"Error en conexión Telnet: Timeout al conectar a {parameters.ip}:{parameters.port}"
        }
    except Exception as e:
        logger.error(f"Error en Telnet: {str(e)}\nTraceback: {traceback.format_exc()}")
        return {
            "success": False,
            "outputs": [],
            "error": f"Error en conexión/comandos Telnet: {str(e)}"
        }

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