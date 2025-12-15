import pexpect
import time

def ejecutar_comando_telnet(host, port, comando, timeout_lectura=2):
    """
    Ejecuta un comando vía Telnet en cualquier dispositivo.
    No depende de un prompt específico.
    """
    child = pexpect.spawn(f"telnet {host} {port}", encoding="utf-8", timeout=20)
    child.logfile = open("debug_telnet.log", "w")

    # Esperar conexión inicial
    child.expect("Escape character is '\\^]'.", timeout=10)

    # Enviar ENTER para “despertar” el dispositivo
    child.sendline("")
    time.sleep(0.5)

    # Enviar comando
    child.sendline(comando)

    # Leer todo lo que llegue hasta que no haya más salida
    salida = ""
    while True:
        try:
            salida_parcial = child.read_nonblocking(size=1024, timeout=timeout_lectura)
            salida += salida_parcial
        except pexpect.TIMEOUT:
            # No llega más información → asumimos que terminó
            break
        except pexpect.EOF:
            break

    # Cerrar sesión
    child.sendline("exit")
    child.close()

    return salida.strip()

if __name__ == "__main__":
    resultado = ejecutar_comando_telnet("192.168.56.101", 32771, "show ip")
    print("Salida del dispositivo:")
    print(resultado)
