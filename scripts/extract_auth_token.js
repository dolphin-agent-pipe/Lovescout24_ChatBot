'use strict';

function logAuth(label, value) {
  if (value && String(value).length > 10) {
    console.log(label + String(value));
  }
}

Java.perform(function () {
  var targets = [
    { name: 'Id.b', method: 'c' },
    { name: 'Zn.a', method: 'c' },
    { name: 'p538o8.a', method: 'c' },
  ];

  targets.forEach(function (t) {
  try {
    var Cls = Java.use(t.name);
    if (Cls[t.method]) {
      Cls[t.method].overloads.forEach(function (ovl) {
        ovl.implementation = function () {
          var ret = ovl.apply(this, arguments);
          logAuth('[' + t.name + '.' + t.method + '] ', ret);
          return ret;
        };
      });
    }
  } catch (e) {
    console.log('skip ' + t.name + ': ' + e);
  }
  });

  try {
    var Interceptor = Java.use('okhttp3.Interceptor');
    var Chain = Java.use('okhttp3.Interceptor$Chain');
    // Hook Ld.d.intercept via finding class by name
    var LdD = Java.use('Ld.d');
    LdD.intercept.implementation = function (chain) {
      var response = this.intercept(chain);
      return response;
    };
  } catch (e) {}

  try {
    var RequestBuilder = Java.use('okhttp3.Request$Builder');
    RequestBuilder.addHeader.overload('java.lang.String', 'java.lang.String').implementation = function (k, v) {
      if (k && k.toLowerCase() === 'authorization') {
        logAuth('[OkHttp Authorization] ', v);
      }
      return this.addHeader(k, v);
    };
    RequestBuilder.header.overload('java.lang.String', 'java.lang.String').implementation = function (k, v) {
      if (k && k.toLowerCase() === 'authorization') {
        logAuth('[OkHttp Authorization] ', v);
      }
      return this.header(k, v);
    };
  } catch (e) {
    console.log('okhttp hook err: ' + e);
  }

  console.log('hooks installed; open LoveScout or wait for API calls');
});