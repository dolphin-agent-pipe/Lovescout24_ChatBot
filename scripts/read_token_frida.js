'use strict';

Java.perform(function () {
  function log(s) {
    console.log(String(s));
  }

  var keys = [
    'credentials_encrypted_auth_token',
    'HOST_NAME',
    'APP_INSTALL_ID',
    'HAS_MIGRATED_AUTH_TOKEN_TO_ENCRYPTED_SHARED_PREFS',
  ];

  try {
    var app = Java.use('android.app.ActivityThread').currentApplication();
    var ctx = app.getApplicationContext();
    var PdD = Java.use('Pd.d');
    var store = PdD.$new(ctx);
    keys.forEach(function (k) {
      if (store.contains(k)) {
        log(k + '=' + store.getString(k, null));
      }
    });

    Java.choose('Zn.a', {
      onMatch: function (inst) {
        log('sessionToken=' + inst.h());
        log('hostName=' + inst.g());
        var tok = inst.c();
        log('AUTH_TOKEN=' + tok);
        log('AUTH_TOKEN_LEN=' + (tok ? tok.length : 0));
      },
      onComplete: function () {},
    });

    Java.choose('Id.b', {
      onMatch: function (inst) {
        log('Id.b.authToken=' + inst.c());
        log('Id.b.sessionToken=' + inst.h());
      },
      onComplete: function () {},
    });
  } catch (e) {
    log('ERR ' + e);
  }
});