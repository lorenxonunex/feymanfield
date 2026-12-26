# FaymanLive en FeymanField

Abre FaymanLive en el menú. Configura la URL de Strata con el prefijo que corresponda, normalmente terminado en /v1, y escribe el identificador del modelo. Probar chat envía una consulta corta al servidor. La clave de chat solo se conserva en memoria. La conexión a Strata usa la URL que se configura en Ajustes y se realiza por el servidor de FeymanField. El modelo predeterminado es qwen4-35b-a3b-ud-q4_k_xl. Deja la clave vacía si Strata no la requiere. Para otras direcciones el navegador se conecta directamente y el servidor debe permitir solicitudes desde el origen de la app por CORS.

Para hablar por micrófono, usa localhost o HTTPS. Whisper de FeymanField almacena la grabación como referencia en tu cuenta. También puedes configurar un servicio de transcripción por API. Revisa el texto antes de enviarlo.

## Conversación en vivo

Elige Conversación en vivo en Salida para usar el retrato preparado, sin volver a cargar la foto. El navegador mueve la cabeza, los ojos y los labios con posiciones calculadas a partir del MP4. La sincronización es aproximada. El movimiento de profundidad requiere WebGL 2. Los dos archivos del retrato están en data/outputs y pertenecen a la cuenta que lo creó. El modelo de profundidad onnx-community/depth-anything-v2-small está en el HDD en models/faymanlive.

Pulsa Iniciar manos libres para hablar por turnos. El reconocimiento del navegador puede usar servicios externos. Con Interrumpir se detienen la voz y el micrófono. Si la función no está disponible, puedes escribir y pulsar Enter, o grabar con Whisper. Strata devuelve cada respuesta completa antes de que empiece la voz. La rapidez depende de su carga. Este modo usa la voz del navegador y no cuesta Fotons de OmniVoice.

## Videos por respuesta

Selecciona una foto JPG o PNG con una sola cara frontal, iluminada y grande. Los dos modos locales de MuseTalk aceptan fotos. El modo de video por API admite otros formatos según el servicio externo.

- Foto + MuseTalk + OmniVoice usa el motor de voz existente de FeymanField. La síntesis cuesta 1 Foton de la aplicación por respuesta y se guarda en el historial de audio. Si falla el video después de sintetizar, el cargo de voz puede permanecer.
- Foto + MuseTalk + TTS por API solicita WAV a la URL de síntesis configurada. El texto de respuesta se envía a ese servicio. La foto y el audio van al servidor de FeymanField.
- Voz del navegador reproduce el texto sin animar la foto. La voz podría depender de un servicio externo del navegador.

El render local produce clips de hasta 30 segundos a 25 fps. La cara permanece fija y MuseTalk genera la zona de la boca. Se realiza un render por turno. Interrumpir detiene la reproducción y cancela la solicitud. La velocidad depende de la GPU y de la carga del equipo.

## Archivos y pruebas

Los pesos nuevos están en models/faymanlive dentro de la instalación de instalación local. El descargador vendor/faymanlive/download.py comprueba que el destino sea un HDD, descarga parciales en el mismo directorio y verifica el contenido con los hashes de Hugging Face. El proceso de render usa pesos locales, sin descargas automáticas. El Whisper de transcripción y OmniVoice siguen en las rutas existentes de la app.

Desde la raíz de FeymanField, la prueba de CPU se ejecuta con
`vendor/feyman-engine/app/env/bin/python -B vendor/faymanlive/test_local.py`.
Usa un cuadro gris y una señal breve. Comprueba la generación de video con audio, sin verificar la calidad de los labios en una persona.

Las fuentes de pesos son TMElyralab/MuseTalk (v1.5), stabilityai/sd-vae-ft-mse y openai/whisper-tiny en Hugging Face. El adaptador local usa detección frontal OpenCV y una máscara de mezcla elíptica.
