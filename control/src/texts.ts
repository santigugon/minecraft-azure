// ─────────────────────────────────────────────────────────────────────────────
//  TODOS los nombres de comandos y textos del bot. Edita SOLO este archivo.
//
//  Reglas de Discord para nombres de comandos: 1-32 caracteres, minúsculas,
//  sin espacios (usa - o _). Descripciones: máximo 100 caracteres.
//  Si cambias nombres o descripciones, pon [register] en el mensaje del commit
//  para que Discord reciba la lista nueva.
// ─────────────────────────────────────────────────────────────────────────────

export const EMOJI = "🥃";

/** Nombre que la gente escribe en Discord para cada comando. */
export const COMMAND_NAMES = {
  play: "pomos-jugar",
  status: "pomos-estado",
  pack: "pomos-mods",
  stop: "pomos-apagar",
  extend: "pomos-extender",
} as const;

export const COMMAND_DESCRIPTIONS = {
  play: "Que ricky gei prenda el server de Minecraft (tarda unos minutos)",
  status: "¿Está prendido? ¿Quién está jugando? ¿Cuánto tiempo queda?",
  pack: "Link para bajar los mods del server y la dirección",
  stop: "(Solo sangugon) Guardar, respaldar y apagar el server ya",
  extend: "(Solo sangugon) Darle más horas de juego hoy",
  extendHours: "Horas extra (1-3)",
} as const;

const c = (k: keyof typeof COMMAND_NAMES) => `\`/${COMMAND_NAMES[k]}\``;

/** Todos los mensajes. Los `${...}` son datos que el bot rellena solo. */
export const T = {
  // ── /pomos-jugar ──
  playStarting: () =>
    `${EMOJI} 🚀 El server de ricky gei está por iniciar, toma como 4 minutos, ahorita manda ricky gei cuando ya esté.`,
  playAlreadyStarting: () => `${EMOJI} ⏳ Ricky gei está chambeando, ahorita te avisa cuando esté.`,
  playShuttingDown: () => `${EMOJI} ⏳ Ricky gei ya le había apagado al server, lo va a volver a prender, aguanta.`,
  playAlreadyRunning: (address: string, online: number, left: string) =>
    `${EMOJI} ✅ Ricky gei ya le prendió. Únete aquí: **${address}** (${online} conectados, quedan ${left} de juego).`,
  playOutOfTime: (resetAt: string) =>
    `${EMOJI} ⛔ Ya se acabó el tiempo por hoy mi chavo, si no se nos acaban los créditos. Se resetea el ${resetAt}.`,
  playAzureError: () => `${EMOJI} ❌ Ricky gei no lo pudo prender, sangugon la cagó en algo, mándale mensaje.`,

  // ── avisos cuando termina de prender ──
  readyPing: (userId: string, address: string, updateNote: string) =>
    `${EMOJI} ✅ <@${userId}> ricky gei ya lo prendió, únete en la dirección **${address}**${updateNote}`,
  readyUpdateNote: (release: string, minecraft: string | undefined) =>
    ` (se actualizó a ${release}${minecraft ? `, Minecraft ${minecraft}` : ""} — usa ${c("pack")} si cambiaron los mods)`,
  startFailed: (userId: string, why: string) =>
    `${EMOJI} ❌ <@${userId}> el server no jala: ${why}. Intenta mandando ${c("play")} otra vez; si no jala dile a sangugon.`,
  tooSlow: (userId: string) =>
    `${EMOJI} ⌛ <@${userId}> ricky gei se está tardando más de lo normal. Checa con ${c("status")}, ya no puedo editar este mensaje.`,

  packModpack: (name: string, url: string, minecraft: string, address: string, curseforge = false, addonUrl?: string) => [
    `${EMOJI} **Modpack del server:** ${name} (Minecraft ${minecraft})`,
    curseforge ? `1. Instala la **CurseForge App**: https://www.curseforge.com/download/app`
               : `1. Instala la **Modrinth App**: https://modrinth.com/app`,
    `2. Abre este link y dale **Instalar** (tiene que ser ESTA versión): ${url}`,
    ...(addonUrl ? [
      `3. Baja el **complemento POMOS** (mods nuevos; el link dura 24 h): ${addonUrl}`,
      "   Descomprímelo y abre **INSTALAR-Windows.bat** (Mac: clic derecho en **instalar-mac.command** → Abrir). Instrucciones en LEEME.txt.",
      `4. Juega desde ese perfil y entra a **${address}**`,
    ] : [`3. Juega desde esa instancia y entra a **${address}**`]),
  ].join("\n"),

  // ── /pomos-apagar y /pomos-extender (solo sangugon) ──
  stopRequested: () =>
    `${EMOJI} 🛑 Ricky gei lo va a apagar. Los que estén jugando tienen 60 segundos de aviso, luego se guarda el mundo, se respalda y se apaga.`,
  stopAlreadyOff: () => `${EMOJI} Ricky gei ya lo tenía apagado.`,
  extendOk: (hours: number, left: string) =>
    `${EMOJI} ✅ Ricky gei le dio ${hours} h más (hoy, esta sesión y este mes). Ahora quedan ${left} de juego.`,
  extendFail: (reason: string) => `${EMOJI} ❌ No se pudo dar más tiempo: ${reason}`,

  // ── /pomos-mods ──
  packNone: () => `${EMOJI} Ricky gei todavía no ha publicado ninguna versión.`,
  packNoMods: () => "• ninguno — Minecraft normal, puedes entrar sin mods",
  pack: (release: string, minecraft: string, loader: string, url: string, mods: string, address: string) => [
    `${EMOJI} **Mods del server** (versión \`${release}\`) — Minecraft **${minecraft}**, ${loader}`,
    `Descarga (el link dura 24 h): ${url}`,
    "Cómo instalar: abre **Modrinth App** o **Prism Launcher** → *Agregar instancia / Importar* → escoge el archivo `.mrpack`.",
    `Mods para jugadores:\n${mods}`,
    `Dirección del server: **${address}**`,
  ].join("\n"),

  // ── /pomos-estado ──
  statusTitle: () => `${EMOJI} **Estado del server de ricky gei**`,
  statusVm: {
    running: "🟢 prendido", starting: "🟡 prendiendo", stopping: "🟡 apagando", stopped: "🟠 detenido (todavía cobra)",
    deallocating: "🟡 apagando", deallocated: "⚫ apagado (no cobra)", unknown: "❔ quién sabe",
  } as Record<string, string>,
  statusLabels: {
    vm: "Máquina en Azure", minecraft: "Minecraft", players: "Conectados", autoOff: "Se apaga solo en",
    address: "Dirección", restartQueued: "Reinicio pendiente", lastProblem: "Último problema", release: "Versión",
    pending: "pendiente", update: "Actualización", timeLeft: "Tiempo de juego que queda", spend: "Gasto estimado este mes",
    lastShutdown: "Último apagado",
  },
  statusMinecraftOff: () => `apagado — usa ${c("play")} para prenderlo`,
  statusWaitingVm: "esperando a que prenda la máquina",
  statusNoReport: "sin reporte reciente",
  statusAutoOff: (left: string) => `~${left} si nadie entra`,
  statusRestartQueued: "sí (después de que termine de apagarse)",
  statusTimeLeft: (min: string, today: string, todayCap: number, session: string, sessionCap: number, month: string, monthCap: number) =>
    `${min} (hoy ${today} de ${todayCap} h · sesión ${session} de ${sessionCap} h · mes ${month} de ${monthCap} h). Se resetea a las 00:00 UTC.`,
  statusSpend: (usd: string, hours: string) => `~$${usd} USD (${hours} h de server)`,
  statusUncleanSave: " ⚠️ no se confirmó el guardado",
  statusBackupFailed: " ⚠️ falló el respaldo",
  phases: {
    booting: "prendiendo la máquina", applying_update: "aplicando una actualización",
    testing_update: "probando la actualización en una copia del mundo", starting_minecraft: "Minecraft arrancando",
    ready: "listo", idle_countdown: "listo (no hay nadie)", shutdown_intent: "a punto de apagarse (no hay nadie)",
    stopping: "guardando y apagando", backing_up: "respaldando el mundo", deallocating: "apagando la máquina",
    failed: "falló", restarting_after_crash: "reiniciando después de un crash",
  } as Record<string, string>,

  // ── permisos y errores ──
  wrongServer: () => `${EMOJI} ⛔ Este bot solo jala en el Discord de POMOS.`,
  ownerOnly: () => `${EMOJI} ⛔ Nomás sangugon puede usar este comando.`,
  missingRole: () => `${EMOJI} ⛔ No tienes el rol para usar este bot.`,
  duplicate: () => `${EMOJI} Ricky gei ya está atendiendo eso.`,
  unknownCommand: () => `${EMOJI} No conozco ese comando.`,
  genericError: () => `${EMOJI} ❌ Algo tronó. Intenta otra vez en un minuto.`,
};
