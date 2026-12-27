// The owner's pause as the window counts it down, the welcome when it is
// over, and the window's own bar on screens that cover the app.

export default {
  ownerPause: {
    noticeTitle: 'Dannify is paused',
    noticeText: 'The music stopped for now. Dannify opens again by itself.',
    backAt: 'Back at {time}',
    backOn: 'Back {day} at {time}',
    since: 'Paused since {time}',
    lifting: 'Opening again…',
    checksItself: 'Dannify checks by itself and opens the moment it can.',
    stillPaused: 'Still paused. Checked just now.',
    unreachable: 'Not reachable right now. Dannify keeps trying by itself.',
    soon: 'Dannify pauses at {time}.',
    soonUntil: 'Dannify pauses at {time}, back at {end}.',
  },

  sendErrors: {
    label: 'Tell the owner about errors',
    hint: 'When something goes wrong in Dannify, what it was and where in Dannify, so it gets fixed. Nothing about you or what you play.',
  },
  installId: {
    label: 'This copy’s id',
    hint: 'If the owner of Dannify asks for it, to switch something on or off for this copy only. It names this copy, never you.',
    copy: 'Copy',
    copied: 'Copied',
  },
  welcomeBack: {
    eyebrow: 'Welcome back',
    title: 'Dannify is back',
    line: 'Thanks for waiting. Everything is right where you left it.',
    resume: 'Play where you left off',
    go: 'Let’s go',
  },
  // What Dannify says outside itself: its notifications.
  notices: {
    previewsRow: 'Show messages in notifications',
    previewsHint: 'Off: a notification only says there is a new message. The words stay in Dannify.',
    hiddenMessage: 'New message in Listen together',
    hiddenMention: 'Someone mentioned you in Listen together',
    hiddenKnock: 'Someone is asking to join your room',
    updateReadyTitle: 'Dannify {version} is ready',
    updateReadyText: 'Restart Dannify when it suits you. Your music carries on where it was.',
    updateFailedTitle: 'Dannify could not get its update',
    updateFailedText: 'It will try again by itself. Open it to see more.',
    updateDoneTitle: 'Dannify is up to date',
    updateDoneText: 'You now have {version}.',
  },
}
