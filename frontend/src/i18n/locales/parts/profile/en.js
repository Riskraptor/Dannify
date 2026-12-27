// Your Dannify profile (a name and a picture of your own: model/me.js,
// components/profile/ProfileEditor.vue), likes that need no Google account
// (model/account.js), and picking which of the Google account's channels is
// used (components/settings/SettingsAccount.vue).

export default {
  profile: {
    title: 'Your profile',
    you: 'You',
    edit: 'Edit profile',
    section: 'Profile',
    hint: 'Your name and picture in Dannify, on this device.',
    addName: 'Add your name',
    name: 'Name',
    namePlaceholder: 'Your name',
    addPicture: 'Add picture',
    changePicture: 'Change picture',
    removePicture: 'Remove picture',
    done: 'Done',
    pictureBig: 'That picture is too big. Try another.',
    pictureType: 'That file isn’t a picture.',
    pictureFailed: 'Could not save the picture. Try again.',
    nameFailed: 'Could not save your name. Try again.',
    likedEmptyText: 'Songs you like land here.',
    likedEmptySignedOut: 'Songs you like land here. Sign in with Google to bring your account’s likes too.',
    signOutAskText:
      'Your downloads and the songs you liked here stay on this device. Your account’s likes and playlists come back when you sign in again.',
    channel: 'Channel',
    channelHint: 'Which of your Google account’s channels Dannify uses',
    channelMain: 'Main channel',
    channelSwitched: 'Now using {name}',
    channelFailed: 'Could not switch channels. Try again.',
  },
}
