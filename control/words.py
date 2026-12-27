"""Words ready to use, in the six languages the app speaks: for a pause, a
notice, a part switched off and the welcome back; and what each part does
when it is switched off, said plainly for the owner.

The app shows the reader's language when the owner wrote it, else English.
"""

from __future__ import annotations

from typing import NamedTuple


class Template(NamedTuple):
    key: str
    title: str
    text: dict[str, str]


PAUSE_TEMPLATES = (
    Template('maintenance', 'Maintenance', {
        'en': 'Dannify is resting for a little maintenance. We’ll be back soon, and your saved music is safe.',
        'fr': 'Dannify fait une courte pause pour maintenance. Nous revenons bientôt, et votre musique enregistrée est en sécurité.',
        'es': 'Dannify está en una breve pausa por mantenimiento. Volvemos pronto, y tu música guardada está a salvo.',
        'pt': 'O Dannify está numa breve pausa para manutenção. Voltamos logo, e as suas músicas salvas estão seguras.',
        'de': 'Dannify macht eine kurze Wartungspause. Wir sind bald zurück, und deine gespeicherte Musik ist sicher.',
        'sw': 'Dannify imesimama kwa muda kwa ajili ya matengenezo. Tutarudi hivi karibuni, na muziki wako uliohifadhiwa uko salama.',
    }),
    Template('problem', 'Fixing a problem', {
        'en': 'We found a problem and paused Dannify while we fix it. Thank you for your patience.',
        'fr': 'Nous avons trouvé un problème et mis Dannify en pause le temps de le corriger. Merci de votre patience.',
        'es': 'Encontramos un problema y pausamos Dannify mientras lo arreglamos. Gracias por tu paciencia.',
        'pt': 'Encontrámos um problema e pausámos o Dannify enquanto o corrigimos. Obrigado pela paciência.',
        'de': 'Wir haben ein Problem gefunden und Dannify pausiert, bis es behoben ist. Danke für deine Geduld.',
        'sw': 'Tumepata tatizo na tumesimamisha Dannify tunapolirekebisha. Asante kwa uvumilivu wako.',
    }),
    Template('security', 'Security fix', {
        'en': 'Dannify is paused to keep you safe while we fix a security issue. An update is on its way.',
        'fr': 'Dannify est en pause pour votre sécurité, le temps de corriger un problème de sécurité. Une mise à jour arrive.',
        'es': 'Dannify está en pausa para protegerte mientras corregimos un problema de seguridad. Una actualización está en camino.',
        'pt': 'O Dannify está em pausa para sua segurança enquanto corrigimos um problema de segurança. Uma atualização está a caminho.',
        'de': 'Dannify ist zu deiner Sicherheit pausiert, während wir ein Sicherheitsproblem beheben. Ein Update ist unterwegs.',
        'sw': 'Dannify imesimamishwa kwa usalama wako tunaporekebisha tatizo la usalama. Sasisho linakuja.',
    }),
    Template('update', 'Update needed', {
        'en': 'Please update Dannify to keep listening. The new version is ready.',
        'fr': 'Veuillez mettre à jour Dannify pour continuer à écouter. La nouvelle version est prête.',
        'es': 'Actualiza Dannify para seguir escuchando. La nueva versión está lista.',
        'pt': 'Atualize o Dannify para continuar a ouvir. A nova versão está pronta.',
        'de': 'Bitte aktualisiere Dannify, um weiterzuhören. Die neue Version ist bereit.',
        'sw': 'Tafadhali sasisha Dannify ili uendelee kusikiliza. Toleo jipya liko tayari.',
    }),
    Template('break', 'Short break', {
        'en': 'Dannify is taking a short break. Back in a moment.',
        'fr': 'Dannify fait une petite pause. De retour dans un instant.',
        'es': 'Dannify se toma un breve descanso. Volvemos en un momento.',
        'pt': 'O Dannify está a fazer uma pausa rápida. Voltamos num instante.',
        'de': 'Dannify macht eine kurze Pause. Gleich wieder da.',
        'sw': 'Dannify inapumzika kidogo. Tutarudi baada ya muda mfupi.',
    }),
)

WELCOME_TEMPLATES = (
    Template('back', 'We’re back', {
        'en': 'We’re back! Thank you for waiting. Enjoy the music.',
        'fr': 'Nous sommes de retour ! Merci d’avoir patienté. Bonne écoute.',
        'es': '¡Ya estamos de vuelta! Gracias por esperar. Disfruta de la música.',
        'pt': 'Estamos de volta! Obrigado por esperar. Aproveite a música.',
        'de': 'Wir sind zurück! Danke fürs Warten. Viel Spaß mit der Musik.',
        'sw': 'Tumerudi! Asante kwa kusubiri. Furahia muziki.',
    }),
    Template('better', 'Back and better', {
        'en': 'Dannify is back, better than before. Thank you for your patience!',
        'fr': 'Dannify est de retour, encore meilleur. Merci de votre patience !',
        'es': 'Dannify ha vuelto, mejor que antes. ¡Gracias por tu paciencia!',
        'pt': 'O Dannify voltou, melhor do que antes. Obrigado pela paciência!',
        'de': 'Dannify ist zurück, besser als zuvor. Danke für deine Geduld!',
        'sw': 'Dannify imerudi, bora kuliko awali. Asante kwa uvumilivu wako!',
    }),
    Template('fixed', 'All fixed', {
        'en': 'All fixed! Everything works again. Thanks for sticking with us.',
        'fr': 'Tout est réparé ! Tout fonctionne à nouveau. Merci de votre fidélité.',
        'es': '¡Todo arreglado! Todo funciona de nuevo. Gracias por seguir con nosotros.',
        'pt': 'Tudo resolvido! Tudo funciona de novo. Obrigado por ficar connosco.',
        'de': 'Alles behoben! Alles funktioniert wieder. Danke, dass du dabei bleibst.',
        'sw': 'Kila kitu kimerekebishwa! Kila kitu kinafanya kazi tena. Asante kwa kuwa nasi.',
    }),
)

NOTICE_TEMPLATES = (
    Template('soon', 'Maintenance soon', {
        'en': 'Heads up: Dannify will pause briefly for maintenance soon.',
        'fr': 'Info : Dannify fera bientôt une courte pause pour maintenance.',
        'es': 'Aviso: Dannify hará pronto una breve pausa por mantenimiento.',
        'pt': 'Aviso: o Dannify fará em breve uma pausa rápida para manutenção.',
        'de': 'Hinweis: Dannify macht bald eine kurze Wartungspause.',
        'sw': 'Taarifa: Dannify itasimama kwa muda mfupi hivi karibuni kwa matengenezo.',
    }),
    Template('songs', 'Songs trouble', {
        'en': 'Some songs may not play right now. We’re working on it.',
        'fr': 'Certains titres ne se lancent pas pour le moment. Nous y travaillons.',
        'es': 'Algunas canciones pueden no reproducirse ahora mismo. Estamos en ello.',
        'pt': 'Algumas músicas podem não tocar agora. Estamos a trabalhar nisso.',
        'de': 'Einige Songs lassen sich gerade nicht abspielen. Wir arbeiten daran.',
        'sw': 'Baadhi ya nyimbo huenda zisicheze kwa sasa. Tunashughulikia.',
    }),
    Template('update', 'New version', {
        'en': 'A new version of Dannify is out. Update for the latest fixes.',
        'fr': 'Une nouvelle version de Dannify est disponible. Mettez à jour pour les derniers correctifs.',
        'es': 'Hay una nueva versión de Dannify. Actualiza para tener las últimas correcciones.',
        'pt': 'Saiu uma nova versão do Dannify. Atualize para ter as correções mais recentes.',
        'de': 'Eine neue Dannify-Version ist da. Aktualisiere für die neuesten Korrekturen.',
        'sw': 'Toleo jipya la Dannify limetoka. Sasisha upate marekebisho mapya.',
    }),
    Template('thanks', 'Thank you', {
        'en': 'Thank you for listening with Dannify!',
        'fr': 'Merci d’écouter avec Dannify !',
        'es': '¡Gracias por escuchar con Dannify!',
        'pt': 'Obrigado por ouvir com o Dannify!',
        'de': 'Danke, dass du mit Dannify hörst!',
        'sw': 'Asante kwa kusikiliza na Dannify!',
    }),
)

OFF_TEMPLATES = (
    Template('resting', 'Back soon', {
        'en': 'This part of Dannify is switched off for now. It will be back soon.',
        'fr': 'Cette partie de Dannify est désactivée pour le moment. Elle reviendra bientôt.',
        'es': 'Esta parte de Dannify está desactivada por ahora. Volverá pronto.',
        'pt': 'Esta parte do Dannify está desativada por agora. Voltará em breve.',
        'de': 'Dieser Teil von Dannify ist vorerst abgeschaltet. Er ist bald zurück.',
        'sw': 'Sehemu hii ya Dannify imezimwa kwa sasa. Itarudi hivi karibuni.',
    }),
    Template('fixing', 'Being fixed', {
        'en': 'We’re fixing this part of Dannify. Everything else keeps working.',
        'fr': 'Nous réparons cette partie de Dannify. Tout le reste fonctionne.',
        'es': 'Estamos arreglando esta parte de Dannify. Todo lo demás sigue funcionando.',
        'pt': 'Estamos a corrigir esta parte do Dannify. Todo o resto continua a funcionar.',
        'de': 'Wir reparieren diesen Teil von Dannify. Alles andere funktioniert weiter.',
        'sw': 'Tunarekebisha sehemu hii ya Dannify. Mengine yote yanaendelea kufanya kazi.',
    }),
)

TEMPLATES = {'pause': PAUSE_TEMPLATES, 'welcome': WELCOME_TEMPLATES, 'notice': NOTICE_TEMPLATES, 'off': OFF_TEMPLATES}

DEFAULT_WELCOME = WELCOME_TEMPLATES[0].text


def template(group: str, key: str) -> dict[str, str]:
    for item in TEMPLATES.get(group, ()):
        if item.key == key:
            return dict(item.text)
    return {}


# What switching each part off does, for the owner (control.FEATURES).
PART_DETAILS: dict[str, str] = {
    'streaming': 'Songs from the internet stop playing everywhere. Saved and downloaded music keeps playing, and browsing still works.',
    'downloads': 'New downloads are refused and running ones stop where they are. Songs already saved stay and play.',
    'browse': 'Search, Home, and the artist, album and playlist pages from the internet stop loading. Saved music still works.',
    'lyrics': 'No lyrics are shown, timed or plain.',
    'lyrics_search': 'Looking for lyrics by hand (search and choose) is refused. Lyrics found before still show.',
    'lyrics_publish': 'Publishing lyrics from the lyrics editor is refused.',
    'account': 'Signing in to the YouTube Music account, likes, following, history and account playlists stop. Signing out always works.',
    'links': 'Spotify and YouTube links can no longer be opened or previewed in Dannify.',
    'share': 'Sharing songs, albums and playlists is refused.',
    'reports': 'Problem reports can no longer be sent from the app.',
    'listenbrainz': 'Scrobbling and the other ListenBrainz features stop.',
    'updates': 'Downloading an update from inside the app is refused (the website still works). Careful: this also stops apps fetching an emergency fix.',
    'rooms': 'Listening together stops: rooms cannot be made or joined.',
}

# A small mark for each part in the site (an icon name from ui.ICONS).
PART_ICONS: dict[str, str] = {
    'streaming': 'wave', 'downloads': 'download', 'browse': 'search', 'lyrics': 'quote', 'lyrics_search': 'search',
    'lyrics_publish': 'upload', 'account': 'user', 'links': 'link', 'share': 'share', 'reports': 'flag',
    'listenbrainz': 'chart', 'updates': 'updates', 'rooms': 'users',
}
