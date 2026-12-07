(function () {
  'use strict';

  const cfg = window.SETUP_CONFIG; // set in shell.html
  let currentStep = cfg.currentStep;
  let direction = 'forward'; //back = slide the other way

  function csrfToken() {
    const meta = document.querySelector('meta[name="csrf-token"]');
    return meta ? meta.content : '';
  }

  function updateProgress(step) {
    const fill = document.getElementById('progress-fill');
    const numEl = document.getElementById('step-num');
    const nameEl = document.getElementById('step-name');
    if (fill) fill.style.width = ((step / cfg.totalSteps) * 100) + '%';
    if (numEl) numEl.textContent = step;
    if (nameEl) nameEl.textContent = cfg.stepNames[step] || '';
  }

  function loadStep(n) {
    const box = document.getElementById('step-content');
    const oldFrag = box.querySelector('.step-fragment');

    function go() {
      box.innerHTML = '<div class="step-loader"><div class="spinner"></div></div>'; // spinner while it loads
      fetch('/setup/step/' + n, {
        headers: {
          'X-CSRFToken': csrfToken(),
          'X-Requested-With': 'XMLHttpRequest'
        }
      })
        .then(function (r) { return r.text(); })
        .then(function (html) {
          box.innerHTML = html;
          var frag = box.querySelector('.step-fragment');
          if (frag && direction === 'back') { //slide in from the left when going back
            frag.classList.add('enter-left');
          }
          currentStep = n;
          updateProgress(n);
          bindStepEvents();
        })
        .catch(function () {
          box.innerHTML = '<p style="color:var(--danger);padding:24px 0">Failed to load step. Please refresh.</p>';
        });
    }

    if (oldFrag) {
      oldFrag.classList.add(direction === 'forward' ? 'exit-left' : 'exit-right');
      setTimeout(go, 200); // wait for the exit animation
    } else {
      go();
    }
  }

  function formToJSON(form) {
    var data = {};

    new FormData(form).forEach(function (val, key) { data[key] = val; });
    form.querySelectorAll('input[type="checkbox"]').forEach(function (cb) { // formdata skips unchecked boxes
      data[cb.name] = cb.checked;
    });
    return data;
  }

  function submitStep(n, data) {
    var btn = document.querySelector('#step-form .btn-primary[type="submit"]');
    if (btn) { btn.disabled = true; btn.textContent = 'Saving…'; } //no double submits

    fetch('/setup/step/' + n, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'X-CSRFToken': csrfToken(),
        'X-Requested-With': 'XMLHttpRequest'
      },
      body: JSON.stringify(data)
    })
      .then(function (r) { return r.json(); })
      .then(function (res) {
        if (btn) {
          btn.disabled = false;
          btn.innerHTML = 'Continue <i class="fas fa-arrow-right"></i>';
        }
        if (res.ok) {
          direction = 'forward';
          loadStep(res.next);
        } else {
          showErrors(res.errors || {});
        }
      })
      .catch(function () {
        if (btn) {
          btn.disabled = false;
          btn.innerHTML = 'Continue <i class="fas fa-arrow-right"></i>';
        }
        showGlobalError('Network error. Please try again.');
      });
  }

  function clearErrors() {
    document.querySelectorAll('.field-error').forEach(function (el) { el.textContent = ''; });
    document.querySelectorAll('.field-input').forEach(function (el) {
      el.classList.remove('is-error');
    });
    var banner = document.querySelector('.error-banner');
    if (banner) banner.classList.remove('visible');
  }

  function showErrors(errors) {
    clearErrors();
    var any_err = false;
    Object.keys(errors).forEach(function (key) {
      var msg = errors[key];
      if (key === '_') { showGlobalError(msg); return; } // _ = not tied to a field
      var errEl = document.getElementById(key + '-error');
      var inp = document.getElementById(key) || document.querySelector('[name="' + key + '"]');
      if (errEl) { errEl.textContent = msg; any_err = true; }
      if (inp) { inp.classList.add('is-error'); inp.classList.remove('is-valid'); }
    });
    if (any_err) {
      var card = document.querySelector('.setup-card');
      if (card) {
        card.classList.add('shake');
        setTimeout(function () { card.classList.remove('shake'); }, 400); // same length as the css shake
      }
      var first = document.querySelector('.field-input.is-error');
      if (first) first.scrollIntoView({ behavior: 'smooth', block: 'center' });
    }
  }

  function showGlobalError(msg) {
    var banner = document.querySelector('.error-banner');
    if (!banner) {
      banner = document.createElement('div');
      banner.className = 'error-banner';
      var form = document.getElementById('step-form');
      if (form) form.prepend(banner);
    }
    banner.textContent = msg;
    banner.classList.add('visible');
  }

  function updatePasswordStrength(pw) {
    var bar = document.getElementById('pw-strength');
    if (!bar) return;
    var pts = 0;

    if (pw.length >= 12) pts++; // pw.length >= 8
    if (/[A-Z]/.test(pw)) pts++;
    if (/[a-z]/.test(pw)) pts++;
    if (/[0-9]/.test(pw)) pts++;
    if (/[^A-Za-z0-9]/.test(pw)) pts++;
    var colors = ['#FF3B30', '#FF9500', '#FFCC00', '#34C759', '#34C759']; // red to green
    var widths = ['20%', '40%', '60%', '80%', '100%'];
    bar.style.setProperty('--pw-strength', pts > 0 ? widths[pts - 1] : '0%');
    bar.style.setProperty('--pw-color', pts > 0 ? colors[pts - 1] : 'transparent');
  }

  function bindGenerateSecret() {
    var btn = document.getElementById('generate-secret-btn');
    if (!btn) return;
    btn.addEventListener('click', function () {
      fetch('/setup/generate-secret', {
        method: 'POST',
        headers: {
          'X-CSRFToken': csrfToken(),
          'X-Requested-With': 'XMLHttpRequest'
        }
      })
        .then(function (r) { return r.json(); })
        .then(function (res) {
          var input = document.getElementById('secret_key');
          if (input) {
            input.value = res.key;
            input.classList.add('is-valid');
            input.classList.remove('is-error');
            var errEl = document.getElementById('secret_key-error');
            if (errEl) errEl.textContent = '';
          }
        });
    });
  }

  function bindPasswordToggles() {
    document.querySelectorAll('.btn-toggle-pw').forEach(function (btn) {
      btn.addEventListener('click', function () {
        var tid = btn.dataset.target;
        var input = document.getElementById(tid);
        if (!input) return;
        var hidden = input.type === 'password';
        input.type = hidden ? 'text' : 'password';
        var icon = btn.querySelector('i');
        if (icon) icon.className = hidden ? 'fas fa-eye-slash' : 'fas fa-eye';
      });
    });
  }

  function bindCollapsibles() {
    document.querySelectorAll('.collapsible-trigger').forEach(function (trigger) {
      trigger.addEventListener('click', function () {
        var body = document.getElementById(trigger.dataset.target);
        if (!body) return;
        var open = body.classList.toggle('open');
        trigger.classList.toggle('open', open);
      });
    });
  }

  function bindFinish() {
    var btn = document.getElementById('finish-btn');
    if (!btn) return;
    btn.addEventListener('click', function () {
      btn.disabled = true;
      btn.textContent = 'Launching…';
      fetch('/setup/finish', {
        method: 'POST',
        headers: {
          'X-CSRFToken': csrfToken(),
          'X-Requested-With': 'XMLHttpRequest'
        }
      })
        .then(function (r) { return r.json(); })
        .then(function (res) {
          if (res.ok) {
            showSuccess();
            setTimeout(function () { window.location.href = res.redirect; }, 2200); // let the success animation play
          } else {
            btn.disabled = false;
            btn.innerHTML = '<i class="fas fa-rocket"></i> Confirm & Launch';
            showGlobalError(res.error || 'Could not finalize setup. Please complete all required steps.');
          }
        })
        .catch(function () {
          btn.disabled = false;
          btn.innerHTML = '<i class="fas fa-rocket"></i> Confirm & Launch';
          showGlobalError('Network error. Please try again.');
        });
    });
  }

  function showSuccess() {
    var nameNode = document.getElementById('review-app-name');
    var appName = nameNode ? nameNode.textContent.trim() : 'Your App';
    var overlay = document.querySelector('.success-overlay');

    if (!overlay) return;
    overlay.innerHTML =
      '<div class="success-check"><i class="fas fa-check"></i></div>' +
      '<div class="success-title">Welcome to ' + appName + '</div>' +
      '<div class="success-subtitle">Your system is ready. Please sign in to continue.</div>';
    requestAnimationFrame(function () { overlay.classList.add('visible'); });
  }

  function bindCredentialsUpload() {
    var btn = document.getElementById('creds-upload-btn');
    var fileInp = document.getElementById('creds-file-input');
    var status = document.getElementById('creds-upload-status');
    var hidden = document.getElementById('google_sheets_credentials_file');
    if (!btn || !fileInp) return;

    btn.addEventListener('click', function () { fileInp.click(); });

    fileInp.addEventListener('change', function () {
      var file = fileInp.files[0];
      if (!file) return;
      status.innerHTML = '<i class="fas fa-spinner fa-spin"></i> Uploading…';
      btn.disabled = true;

      var fd = new FormData();
      fd.append('file', file);

      fetch('/setup/upload-credentials', {
        method: 'POST',
        headers: {
          'X-CSRFToken': csrfToken(),
          'X-Requested-With': 'XMLHttpRequest'
        },
        body: fd
      })
        .then(function (r) { return r.json(); })
        .then(function (res) {
          btn.disabled = false;
          if (res.ok) {
            hidden.value = res.path;
            status.innerHTML = '<i class="fas fa-check-circle" style="color:#34C759"></i> ' + file.name;
            var errEl = document.getElementById('google_sheets_credentials_file-error');
            if (errEl) errEl.textContent = '';
          } else {
            status.innerHTML = '<i class="fas fa-times-circle" style="color:#FF3B30"></i> ' + (res.error || 'Upload failed');
          }
        })
        .catch(function () {
          btn.disabled = false;
          status.innerHTML = '<i class="fas fa-times-circle" style="color:#FF3B30"></i> Network error';
        });
    });
  }

  function bindFaviconUpload() {
    var btn = document.getElementById('favicon-upload-btn');
    var fileInp = document.getElementById('favicon-file-input');
    var status = document.getElementById('favicon-upload-status');
    var hidden = document.getElementById('favicon_path');
    if (!btn || !fileInp) return;

    btn.addEventListener('click', function () { fileInp.click(); });

    fileInp.addEventListener('change', function () {
      var file = fileInp.files[0];
      if (!file) return;

      if (file.size > 512 * 1024) { //512 kb max
        status.innerHTML = '<i class="fas fa-times-circle" style="color:#FF3B30"></i> File too large (max 512 KB)';
        var errEl = document.getElementById('favicon_path-error');
        if (errEl) errEl.textContent = 'Favicon must be under 512 KB';
        return;
      }

      status.innerHTML = '<i class="fas fa-spinner fa-spin"></i> Uploading…';
      btn.disabled = true;

      var fd = new FormData();
      fd.append('file', file);

      fetch('/setup/upload-favicon', {
        method: 'POST',
        headers: {
          'X-CSRFToken': csrfToken(),
          'X-Requested-With': 'XMLHttpRequest'
        },
        body: fd
      })
        .then(function (r) { return r.json(); })
        .then(function (res) {
          btn.disabled = false;
          if (res.ok) {
            hidden.value = res.filename;
            status.innerHTML = '<i class="fas fa-check-circle" style="color:#34C759"></i> ' + res.filename;
            var errEl = document.getElementById('favicon_path-error');
            if (errEl) errEl.textContent = '';
          } else {
            status.innerHTML = '<i class="fas fa-times-circle" style="color:#FF3B30"></i> ' + (res.error || 'Upload failed');
          }
        })
        .catch(function () {
          btn.disabled = false;
          status.innerHTML = '<i class="fas fa-times-circle" style="color:#FF3B30"></i> Network error';
        });
    });
  }

  function bindStepEvents() {
    var form = document.getElementById('step-form');
    if (form) {
      form.addEventListener('submit', function (e) {
        e.preventDefault();

        clearErrors();
        submitStep(currentStep, formToJSON(form));
      });
    }

    var backBtn = document.querySelector('.btn-back');
    if (backBtn) {
      backBtn.addEventListener('click', function () {
        if (currentStep > 1) { direction = 'back'; loadStep(currentStep - 1); } // cant go back from step 1
      });
    }

    var skipBtn = document.querySelector('.btn-skip');
    if (skipBtn) {
      skipBtn.addEventListener('click', function () {
        fetch('/setup/step/' + currentStep, {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            'X-CSRFToken': csrfToken(),
            'X-Requested-With': 'XMLHttpRequest'
          },
          body: JSON.stringify({ _skipped: true }) //step handler checks _skipped
        })
          .then(function (r) { return r.json(); })
          .then(function (res) {
            if (res.ok) { direction = 'forward'; loadStep(res.next); }
          });
      });
    }

    document.querySelectorAll('.field-input').forEach(function (input) {
      input.addEventListener('blur', function () {
        if (input.value.trim()) { // just non empty, real checks are server side
          input.classList.add('is-valid');
          input.classList.remove('is-error');
          var errEl = document.getElementById(input.name + '-error');
          if (errEl) errEl.textContent = '';
        }
      });
    });

    var pwInp = document.getElementById('password');
    if (pwInp) {
      pwInp.addEventListener('input', function () { updatePasswordStrength(pwInp.value); });
    }

    bindGenerateSecret();
    bindPasswordToggles();
    bindCollapsibles();
    bindFinish();
    bindCredentialsUpload();
    bindFaviconUpload();

  }

  document.addEventListener('DOMContentLoaded', function () {
    updateProgress(currentStep);
    loadStep(currentStep); // resume where they left off
  });

})();
