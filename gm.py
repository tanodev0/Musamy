"""Nombres de los 128 instrumentos General MIDI (programa 0-127)."""

FAMILIES = [
    "Pianos", "Percusión cromática", "Órganos", "Guitarras",
    "Bajos", "Cuerdas", "Conjuntos", "Metales",
    "Lengüetas", "Vientos", "Sintes solistas", "Sintes pad",
    "Efectos sinte", "Étnicos", "Percusión", "Efectos de sonido",
]

GM_NAMES = [
    "Piano de cola", "Piano brillante", "Piano eléctrico de cola", "Piano honky-tonk",
    "Piano eléctrico 1", "Piano eléctrico 2", "Clavecín", "Clavinet",
    "Celesta", "Glockenspiel", "Caja de música", "Vibráfono",
    "Marimba", "Xilófono", "Campanas tubulares", "Dulcémele",
    "Órgano Hammond", "Órgano percusivo", "Órgano de rock", "Órgano de iglesia",
    "Armonio", "Acordeón", "Armónica", "Bandoneón",
    "Guitarra clásica", "Guitarra acústica", "Guitarra jazz", "Guitarra eléctrica limpia",
    "Guitarra apagada", "Guitarra saturada", "Guitarra distorsionada", "Armónicos de guitarra",
    "Bajo acústico", "Bajo eléctrico (dedo)", "Bajo eléctrico (púa)", "Bajo sin trastes",
    "Bajo slap 1", "Bajo slap 2", "Bajo sintetizado 1", "Bajo sintetizado 2",
    "Violín", "Viola", "Violonchelo", "Contrabajo",
    "Cuerdas en trémolo", "Cuerdas pizzicato", "Arpa", "Timbales",
    "Cuerdas 1", "Cuerdas 2", "Cuerdas sintetizadas 1", "Cuerdas sintetizadas 2",
    "Coro «Aah»", "Voz «Ooh»", "Voz sintetizada", "Golpe de orquesta",
    "Trompeta", "Trombón", "Tuba", "Trompeta con sordina",
    "Trompa", "Sección de metales", "Metales sintetizados 1", "Metales sintetizados 2",
    "Saxo soprano", "Saxo alto", "Saxo tenor", "Saxo barítono",
    "Oboe", "Corno inglés", "Fagot", "Clarinete",
    "Flautín", "Flauta", "Flauta dulce", "Flauta de pan",
    "Botella soplada", "Shakuhachi", "Silbido", "Ocarina",
    "Solista cuadrada", "Solista sierra", "Solista calíope", "Solista chiff",
    "Solista charango", "Solista voz", "Solista quintas", "Solista bajo",
    "Pad new age", "Pad cálido", "Pad polisinte", "Pad coro",
    "Pad arco", "Pad metálico", "Pad halo", "Pad barrido",
    "FX lluvia", "FX banda sonora", "FX cristal", "FX atmósfera",
    "FX brillo", "FX duendes", "FX ecos", "FX ciencia ficción",
    "Sitar", "Banjo", "Shamisen", "Koto",
    "Kalimba", "Gaita", "Violín folk", "Shanai",
    "Campanilla", "Agogó", "Steel drum", "Caja china",
    "Taiko", "Tom melódico", "Tambor sintetizado", "Platillo invertido",
    "Traste de guitarra", "Respiración", "Olas del mar", "Pájaros",
    "Teléfono", "Helicóptero", "Aplausos", "Disparo",
]

assert len(GM_NAMES) == 128


def instrument_name(program: int, drum: bool = False) -> str:
    return "Batería" if drum else GM_NAMES[program % 128]
