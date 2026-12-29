# 0029. Cada ubicación remota, con sus límites y su corte

- **Estado:** Aceptada
- **Fecha:** 2026-12-29

## Contexto

Una ubicación ([0014](0014-almacenamiento-externo.md)) puede tardar mucho en contestar o no contestar. Mientras tanto ocupa el hilo que la espera, y los hilos son pocos y comunes a toda la aplicación. Que falle una no puede parar el resto, y que fallen varias a la vez tampoco.

## Decisión

- **Dos límites de operaciones a la vez:** uno por ubicación y otro para todas las remotas juntas, siempre menor que el número de hilos. Así queda sitio para la web y el disco local aunque fallen todas.
- **Sin sitio no se espera sin fin:** pasado un momento, `503` con `Retry-After`.
- **Tiempos máximos** en todos los tipos, uno para cada cosa: conectar, consultar (ver una carpeta), leer y escribir. Son del silencio, no del total: una transferencia larga que avanza no se corta.
- **Una consulta tiene también un máximo entero** cuando alguien espera la página. En segundo plano no: una carpeta enorme se tiene que poder indexar. Pasarse de él no cuenta para el corte, porque la ubicación contesta.
- **A quien no contesta no se le repite la pregunta.** Solo se repite al escribir, donde perder una parte estropea toda la subida.
- **Corte:** tras varios fallos seguidos por no responder, la ubicación falla al momento durante un rato. Después se deja pasar una sola operación; si va bien, vuelve a la normalidad sola. Un «no existe» o un «no tienes permiso» no cuentan: ha contestado.
- **Las conexiones se reutilizan** en los tipos donde se mida que compensa.
- **Todo se puede ajustar,** en general y por ubicación, con valores de serie sacados de la prueba de carga.
- **Aislamiento completo:** cada ubicación tiene sus conexiones, sus credenciales y su sesión, aunque dos lleven al mismo servidor. Una biblioteca que comparta algo entre conexiones se usa sin esa parte.
- **Se ve:** el estado de cada ubicación sale en la administración y en las métricas.

## Alternativas consideradas

- **Un grupo de hilos por ubicación:** el hilo que atiende la petición se quedaría esperando igual, y los hilos se multiplican.
- **Código asíncrono:** las bibliotecas de SMB, SFTP y FTP que se usan son síncronas, y seguirían haciendo falta los límites y los cortes.
- **Solo tiempos máximos:** con ocho hilos y diez segundos cada uno, una ubicación caída sigue parando el servidor.

## Consecuencias

- Un límite bajo rechaza trabajo legítimo: cada rechazo se cuenta y se puede ver.
- Con varios procesos, los límites se reparten o se comparten ([0030](0030-varios-procesos.md)).
