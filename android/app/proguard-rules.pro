# Python calls these by name (Backend/dannify/keystore.py and
# lyrics_publish.py): kept as they are.
-keep class app.dannify.KeyVault { *; }
-keep class app.dannify.ProofOfWork { *; }

# The page calls these (frontend/src/desktop/bridge.js).
-keepclassmembers class app.dannify.WebBridge {
    @android.webkit.JavascriptInterface <methods>;
}

# The backend tells the app of the owner's pause through this, by name
# (Backend/dannify/shell/android/host.py: watch_owner).
-keep class app.dannify.OwnerHold$Watch { *; }

# And of messages between the person's devices (host.py: watch_devices).
-keep class app.dannify.DeviceLink$Watch { *; }
