(function () {
  "use strict";

  var MAX_KEY_FILE_BYTES = 16 * 1024;

  function initDropzone() {
    var dropzone = document.getElementById("ssh-key-dropzone");
    var fileInput = document.getElementById("ssh-key-file");
    var textarea = document.getElementById("ssh-public-key");
    var keyNameInput = document.getElementById("ssh-key-name");
    var statusBox = document.getElementById("ssh-key-file-status");
    var statusSummary = document.getElementById("ssh-key-file-summary");
    var clearBtn = document.getElementById("ssh-key-clear");
    var errorBox = document.getElementById("ssh-key-client-error");
    var form = document.getElementById("verify-form");

    if (!dropzone || !fileInput || !textarea) {
      return;
    }

    var dragDepth = 0;

    function showError(message) {
      if (!errorBox) return;
      errorBox.textContent = message;
      errorBox.hidden = false;
    }

    function clearError() {
      if (!errorBox) return;
      errorBox.textContent = "";
      errorBox.hidden = true;
    }

    function setFileStatus(filename, keyText) {
      if (!statusBox || !statusSummary) return;
      var firstToken = keyText.trim().split(/\s+/)[0] || "key";
      statusSummary.textContent = "Loaded " + filename + " (" + firstToken + ")";
      statusBox.hidden = false;
    }

    function clearFileStatus() {
      if (!statusBox || !statusSummary) return;
      statusSummary.textContent = "";
      statusBox.hidden = true;
    }

    function loadKeyFile(file) {
      clearError();
      if (!file) return;

      if (file.size === 0) {
        showError("The selected file is empty.");
        return;
      }
      if (file.size > MAX_KEY_FILE_BYTES) {
        showError("File is too large for an OpenSSH public key (.pub files are typically under 4 KB).");
        return;
      }

      var reader = new FileReader();
      reader.onload = function () {
        var text = typeof reader.result === "string" ? reader.result : "";
        if (text.indexOf("\u0000") !== -1) {
          showError("This looks like a binary file. Please choose a text .pub file (e.g. id_ed25519.pub).");
          return;
        }
        if (text.indexOf("PRIVATE KEY") !== -1) {
          textarea.value = "";
          clearFileStatus();
          fileInput.value = "";
          showError("Do not upload private keys. Select your public key file ending in .pub.");
          return;
        }

        var trimmed = text.trim();
        if (!trimmed) {
          showError("The selected file does not contain an SSH public key.");
          return;
        }

        textarea.value = trimmed;
        textarea.setCustomValidity("");
        if (keyNameInput) {
          keyNameInput.value = file.name;
        }
        setFileStatus(file.name, trimmed);
        fileInput.value = "";
      };
      reader.onerror = function () {
        showError("Could not read the selected file.");
      };
      reader.readAsText(file);
    }

    dropzone.addEventListener("dragenter", function (event) {
      event.preventDefault();
      event.stopPropagation();
      dragDepth += 1;
      dropzone.classList.add("is-dragging");
    });

    dropzone.addEventListener("dragover", function (event) {
      event.preventDefault();
      event.stopPropagation();
      if (event.dataTransfer) {
        event.dataTransfer.dropEffect = "copy";
      }
    });

    dropzone.addEventListener("dragleave", function (event) {
      event.preventDefault();
      event.stopPropagation();
      dragDepth = Math.max(0, dragDepth - 1);
      if (dragDepth === 0) {
        dropzone.classList.remove("is-dragging");
      }
    });

    dropzone.addEventListener("drop", function (event) {
      event.preventDefault();
      event.stopPropagation();
      dragDepth = 0;
      dropzone.classList.remove("is-dragging");

      var files = event.dataTransfer && event.dataTransfer.files;
      if (files && files.length > 0) {
        if (files.length > 1) {
          showError("Please drop a single .pub file.");
          return;
        }
        loadKeyFile(files[0]);
      }
    });

    fileInput.addEventListener("change", function () {
      if (fileInput.files && fileInput.files.length > 0) {
        loadKeyFile(fileInput.files[0]);
      }
    });

    if (clearBtn) {
      clearBtn.addEventListener("click", function () {
        textarea.value = "";
        fileInput.value = "";
        if (keyNameInput) {
          keyNameInput.value = "";
        }
        clearFileStatus();
        clearError();
        textarea.focus();
      });
    }

    textarea.addEventListener("input", function () {
      clearError();
      textarea.setCustomValidity("");
      // A pasted key can belong to a different file from the previous upload.
      if (keyNameInput) keyNameInput.value = "";
      clearFileStatus();
    });

    if (form) {
      form.addEventListener("submit", function (event) {
        var hasText = textarea.value.trim().length > 0;
        var hasFile = fileInput.files && fileInput.files.length > 0;
        if (!hasText && !hasFile) {
          event.preventDefault();
          showError("Drop a .pub file or paste your OpenSSH public key before submitting.");
          textarea.focus();
        }
      });
    }
  }

  function initIdentityEditor() {
    var input = document.getElementById("identity-path");
    if (!input) return;
    var feedback = document.getElementById("identity-feedback");
    var commandPath = document.getElementById("command-identity");
    var configPath = document.getElementById("config-identity");
    var copyButtons = document.querySelectorAll('[data-copy-target="cmd-ssh"], [data-copy-target="ssh-config-snippet"]');

    function update() {
      var path = input.value.replace(/\\/g, "/").replace(/^(?:\$HOME|\$env:USERPROFILE|%USERPROFILE%)\//i, "~/");
      var error = "";
      if (!path.trim()) {
        error = "Enter your key’s filename to enable copying.";
      } else if (path.endsWith(".pub")) {
        error = "Enter the matching private filename without .pub.";
      } else if (!/^(?:~\/|\/|[A-Za-z]:\/)?[\p{L}\p{M}\p{N} .,_@+'()/-]+$/u.test(path) ||
                 path.endsWith("/") || path.split("/").some(part => part === "." || part === "..")) {
        error = "Use a filename or full path with letters, numbers, spaces or common filename punctuation.";
      } else if (!path.includes("/")) {
        path = "~/.ssh/" + path;
      } else if (!/^(?:~\/|\/|[A-Za-z]:\/)/.test(path)) {
        error = "Enter the full path to the key, or just its filename if it is in .ssh.";
      }
      if (error) path = "~/.ssh/YOUR_PRIVATE_KEY";
      // PowerShell and POSIX shells expand $HOME. OpenSSH config expands its own ~.
      commandPath.textContent = '"' + path.replace(/^~\//, "$HOME/") + '"';
      configPath.textContent = '"' + path + '"';
      input.setAttribute("aria-invalid", String(Boolean(error && input.value)));
      feedback.textContent = error;
      copyButtons.forEach(button => { button.disabled = Boolean(error); });
    }

    document.getElementById("identity-editor").hidden = false;
    input.addEventListener("input", update);
    update();
  }

  function initCopyButtons() {
    var buttons = document.querySelectorAll("[data-copy-target]");
    buttons.forEach(function (button) {
      button.addEventListener("click", function () {
        var targetId = button.getAttribute("data-copy-target");
        var target = targetId ? document.getElementById(targetId) : null;
        if (!target || !navigator.clipboard) return;

        var original = button.textContent;
        navigator.clipboard.writeText(target.textContent.trim()).then(function () {
          button.textContent = "Copied!";
          button.classList.add("is-copied");
          window.setTimeout(function () {
            button.textContent = original;
            button.classList.remove("is-copied");
          }, 1800);
        });
      });
    });
  }

  document.addEventListener("DOMContentLoaded", function () {
    initDropzone();
    initIdentityEditor();
    initCopyButtons();
  });
})();
