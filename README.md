# net-command-server

Este proyecto permite la automatización y gestión de configuraciones de red a través de scripts y servicios Python. Está pensado para facilitar la administración de dispositivos de red y la ejecución de comandos de manera centralizada.

## Requisitos

- Python 3.13.7
- uv (para gestión de entornos virtuales y dependencias)
- git

## Instalación y uso

1. **Clona el repositorio:**

   ```bash
   git clone <URL_DEL_REPOSITORIO>
   cd net-command-server
   ```

2. **Crea y activa el entorno virtual con uv (Python 3.13.7):**

   ```bash
   uv venv .venv --python=3.13.7
   source .venv/bin/activate
   ```

3. **Instala las dependencias:**

   ```bash
   uv pip install -r requirements.txt
   ```

4. **Configura el archivo `.env` (solo si usarás herramientas para EVE-NG):**
   - Copia el archivo `.env-template` a `.env` y edítalo con los datos de tu entorno EVE-NG:

   ```bash
   cp .env-template .env
   # Edita .env con tu editor favorito
   ```

   - Este paso es necesario solo si vas a trabajar con las funciones exclusivas para EVE-NG (automatización, comandos remotos, etc).

5. **Prueba el servidor o los scripts principales:**
   ```bash
   python server.py
   ```
6. **Cierra el servidor:**
   ```bash
   CTRL+c
   ```
7. **(Opcional) Integra con MCP:**
   El servidor soporta dos modos de operación MCP configurables en el archivo `.env`:

   ### Modo STDIO (Conexión directa - VS Code)

   Este es el modo estándar para conectar con clientes como VS Code. El servidor se ejecuta como un proceso hijo y se comunica a través de entrada/salida estándar. Para esto el server MCP debe estar apagado, ya que la configuracion colocada en el VS Code lo iniciara automaticamente,

   **Configuración en `mcp.json` de VS Code:**

   ```jsonc
   "netCommand": {
     "command": "uv",
     "args": ["run", "python", "server.py"],
     "cwd": "tu/ruta/a/net-command-server"
   }
   ```

   En el archivo `.env`, asegúrate de establecer `MCP_MODE="stdio"`.

   ### Modo SSE (Server-Sent Events - Remote/Docker)

   Este es el modo recomendado para ejecutar el servidor en entornos remotos, Docker, o con agentes como LangGraph. El servidor se ejecuta como un servicio HTTP que se comunica a través de Server-Sent Events.

   **Ventajas:**
   - Permite ejecutar el servidor en una máquina diferente
   - Ideal para arquitecturas con Docker o Kubernetes
   - Múltiples clientes pueden conectarse simultáneamente
   - No requiere que el cliente tengas acceso directo al código del proyecto

   **Configuración en el `.env`:**

   ```env
   MCP_MODE="sse"
   MCP_HOST="0.0.0.0"
   MCP_PORT="9001"
   ```

   **Configuración en LangGraph (Docker):**

   Cuando ejecutas LangGraph en Docker y el net-command-server está en el host, usa la IP que Docker detecta (172.17.0.1):

   ```jsonc
   "netCommand": {
     "transport": "sse",
     "url": "http://172.17.0.1:9001/sse"
   }
   ```

   **Nota sobre la IP:** `172.17.0.1` es la dirección IP que Docker asigna al host desde dentro de un contenedor. Asegúrate de que el puerto 9001 esté expuesto en tu red local.

---

## Nota

Si tienes problemas instalando todas las dependencias con `requirements.txt` (por ejemplo, por bcc), instala manualmente estas librerías en tu entorno virtual:

```bash
uv pip install paramiko pydantic python-dotenv pexpect mcp
```

Así podrás ejecutar correctamente `python server.py` para probar que funciona localmente y luego cerrarlo para que clientes como VSCode lo abran automaticamente, sin embargo en el caso de de SSE se debe encenderlo para q este siempre escuchando solicitudes.
/media/leo/Nuevo vol/Leonardo Yaranga/AplicacionConfiguracionAutomatizadaDeRedes