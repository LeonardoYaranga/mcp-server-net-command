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
7. **(Opcional) Integra con MCP o LM Studio:**
   Si deseas que el servidor se ejecute automáticamente desde un cliente MCP o LM Studio, agrega la siguiente configuración en el archivo `mcp.json` del cliente que estés usando.
   Asegúrate de ajustar el valor de `"cwd"` al path donde tengas este proyecto en tu máquina:

   ```jsonc
   // "netCommand": {
   //   "command": "uv",
   //   "args": ["run", "python", "server.py"],
   //   "cwd": "/ruta/a/tu/net-command-server"
   // }
   ```

---

## Nota

Si tienes problemas instalando todas las dependencias con `requirements.txt` (por ejemplo, por bcc), instala manualmente estas librerías en tu entorno virtual:

```bash
uv pip install paramiko pydantic python-dotenv pexpect mcp
```

Así podrás ejecutar correctamente `python server.py`.
