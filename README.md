# Roland Verselab MV-1 (`DD003`) — Custom Firmware Research & Tooling

Investigación por ingeniería inversa, documentación técnica de arquitectura y herramientas open-source en Python para el estudio y desarrollo de **Custom Firmware** en el **Roland Verselab MV-1** (código de proyecto interno **`DD003`**, plataforma **Roland BMC / ZEN-Core**).

> **Aviso legal y de seguridad**: Este repositorio contiene **exclusivamente documentación técnica original y herramientas de análisis/empaquetado de sala limpia (clean-room)**. **No** redistribuye ningún binario, ROM, tabla de ondas ni firmware propietario de Roland. Para usar las herramientas necesitas obtener tu propio archivo de actualización oficial (`mv1_sys_*.zip`). Modificar o flashear firmware en hardware real conlleva riesgo de *brick* permanente si no dispones de respaldo físico de la memoria QSPI flash.

---

## Resumen de Hallazgos Clave

- **Contenedor de actualización (`MV1_UPA_up.bin`)**: Archivo **GNU TAR** sin cifrar con 4 particiones (`DD003_C0A`, `DD003_C0C`, `DD003_C1A`, `DD003_C1C`), cada una protegida por **CRC-32 IEEE estándar** y pie ASCII de 48 bytes.
- **Sistema de archivos interno `QSPI`**: Usado en `C0C`, `C1A` y `C1C`, con alineación de 4 KB y checksum de entrada de 16 bits (`uint16` little-endian sum mod `0x10000`, verificado en 36/36 archivos).
- **Arquitectura Dual-Core (`RolandVDN_BMC` / `ESC11`)**:
  - **CORE0 (`DD003_C0A`, `App1_Main` @ `0x60000000`)**: Interfaz de usuario, secuenciador, pads, SD/USB. Su payload en el paquete de actualización está cifrado con un cifrador de bloque de 64 bits en modo ECB (descifrado por el bootloader en `0x00000000`–`0x000bffff`).
  - **CORE1 (`DD003_C1A`, `idm1.bin` @ `0x01100000` + `sdram1.bin` @ `0x61800000`)**: **100% en claro**. Procesador **ARM Cortex-M con FPU** (compilado con ARM Compiler 5 C++ y **577 clases RTTI intactas**) que ejecuta todo el motor **ZEN-Core / BMC**: Renderer de voces, **6 DSPs en cadena (`DSP0`–`DSP5`) + `MDSP`**, ERAM, PDMAC, 95 algoritmos MFX, Vocal Processor, Looper y consola de depuración integrada (`CEZUtilConsole`).
  - **IPC CORE0 ↔ CORE1 (`CORE Box` + `UMDW`)**: CORE0 controla el motor ZEN-Core enviando MIDI, ediciones de parámetros (`RXDT`), comandos de sistema (`CUMDWRxSysCmd`) y User Samples a través de `CPIPCDrv` (`0x4003c000` / `0x40048000`).
- **Bancos de Sonido y Metadatos (`DD003_C0C` + `DD003_C1C`)**: 100% en claro en formato **MUSE**: **3.884 tonos** (`PCMX` + `PCM-EX`), **149 kits de batería**, **875 instrumentos**, **2.803 multisamples (`SPF`)** y **14.447 formas de onda (`WPF`)**.

---

## Documentación Técnica

| Documento | Contenido |
|---|---|
| [ARCHITECTURE_ANALYSIS.md](ARCHITECTURE_ANALYSIS.md) | Resumen ejecutivo de la arquitectura del MV-1 (`DD003`) |
| [docs/01_CONTAINER_AND_QSPI.md](docs/01_CONTAINER_AND_QSPI.md) | Formato exacto de `MV1_UPA_up.bin` (TAR), pie CRC-32, sistema de archivos `QSPI` y cabecera `App1_Main` (`C0A`) |
| [docs/02_CORE1_MEMORY_AND_BMC.md](docs/02_CORE1_MEMORY_AND_BMC.md) | Mapa de memoria de CORE1, tabla de vectores/IRQs (7 DSPs + 16 PDMAC), pipeline de hardware BMC y clases C++ RTTI |
| [docs/03_IPC_UMDW_AND_CONSOLE.md](docs/03_IPC_UMDW_AND_CONSOLE.md) | Comunicación `CORE Box` (`0x4003c000`), protocolo `UMDW`/`RXDT`/SysEx, 3.220 parámetros ZEN-Core y consola `CEZUtilConsole` |
| [docs/04_MUSE_SOUND_FORMATS.md](docs/04_MUSE_SOUND_FORMATS.md) | Estructuras binarias exactas de `PCMX Tone` (`0x598`), `PCM-EX Tone` (`0x660`), `KIT` (`0xd00`), `INST` (`0xd8`), `SPF` (`0x110`) y `WPF` (`0x24`) |
| [docs/05_CUSTOM_FIRMWARE_ROADMAP.md](docs/05_CUSTOM_FIRMWARE_ROADMAP.md) | Hoja de ruta práctica por niveles (Bancos → Motor ZEN-Core CORE1 → OS CORE0) y guía de seguridad hardware |

---

## Herramientas Incluidas (`tools/`)

Todas requieren únicamente **Python 3.8+** (sin dependencias externas).

### 1. `tools/mv1_fw_tool.py` — Inspector, Unpacker y Repacker Bit-a-Bit
```bash
# Verificar todos los CRC-32 y checksums internos QSPI
python3 tools/mv1_fw_tool.py inspect mv1_sys_v182.zip

# Desempaquetar particiones TAR y archivos QSPI con manifest.json
python3 tools/mv1_fw_tool.py unpack mv1_sys_v182.zip ./work_unpacked

# Reempaquetar (recalculando checksums QSPI y CRC-32; bit-a-bit idéntico si no hay cambios)
python3 tools/mv1_fw_tool.py repack ./work_unpacked ./MV1_UPA_repacked.bin
```

### 2. `tools/mv1_preset_parser.py` — Parser, Buscador y Editor de Bancos MUSE
```bash
# Resumen completo de tonos, kits, instrumentos, SPF y WPF
python3 tools/mv1_preset_parser.py summary ./work_unpacked/qspi

# Buscar tonos o instrumentos por nombre
python3 tools/mv1_preset_parser.py search ./work_unpacked/qspi "TR-808"

# Exportar un banco a JSON legible
python3 tools/mv1_preset_parser.py export ./work_unpacked/qspi/DD003_C0C/tn_pcmEx_dd003_0 --limit 10

# Renombrar un tono o kit preservando el tamaño exacto
python3 tools/mv1_preset_parser.py rename ./work_unpacked/qspi/DD003_C0C/tn_pcmEx_dd003_0 0 "Custom 808 BD"
```

### 3. `tools/mv1_core1_analyzer.py` — Analizador Estático de CORE1 (ARM Cortex-M)
```bash
# Tabla de vectores, mapa scatter-load, conteo de clases RTTI y tablas de parámetros
python3 tools/mv1_core1_analyzer.py ./work_unpacked/qspi/DD003_C1A overview

# Listar clases C++ RTTI y direcciones de vtable filtradas
python3 tools/mv1_core1_analyzer.py ./work_unpacked/qspi/DD003_C1A rtti --filter IPC

# Exportar los 3.220+ nombres de parámetros ZEN-Core/MFX a JSON
python3 tools/mv1_core1_analyzer.py ./work_unpacked/qspi/DD003_C1A params -o zencore_params.json

# Escanear constantes literal-pool y llamadas BL de una función Thumb por VA
python3 tools/mv1_core1_analyzer.py ./work_unpacked/qspi/DD003_C1A func 0x61885d19 --len 0x200
```

### Ejecutar Tests
```bash
python3 -m unittest discover -s tests -v
```
