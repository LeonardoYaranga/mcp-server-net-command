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

4. **Ejecuta el servidor o los scripts principales:**
   ```bash
   python server.py
   ```

---

## Nota para usuarios de Windows

Si tienes problemas instalando todas las dependencias con `requirements.txt` (por ejemplo, por bcc o mcp), instala manualmente estas librerías en tu entorno virtual:

```bash
uv pip install paramiko pydantic python-dotenv pexpect mcp
```

Así podrás ejecutar correctamente `python server.py` en Windows. El resto de dependencias pueden instalarse normalmente o solo en Linux.
