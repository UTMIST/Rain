{
  description = "Rain: provision Slurm users from Misty staging";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-26.05";

  outputs = { self, nixpkgs }:
    let
      forLinux = nixpkgs.lib.genAttrs [ "x86_64-linux" "aarch64-linux" ];
      project = builtins.fromTOML (builtins.readFile ./pyproject.toml);
    in
    {
      packages = forLinux (system:
        let
          pkgs = nixpkgs.legacyPackages.${system};
          python = pkgs.python3;
          pythonSources = pkgs.lib.fileset.fileFilter (file: file.hasExt "py");
          rain = python.pkgs.buildPythonApplication {
            pname = project.project.name;
            version = project.project.version;
            pyproject = true;
            src = pkgs.lib.fileset.toSource {
              root = ./.;
              fileset = pkgs.lib.fileset.unions [
                ./pyproject.toml
                ./README.md
                ./deploy
                (pythonSources ./src)
                ./src/rain/ultrasonic-cleaner.png
                ./src/rain/templates
                ./src/rain/static
                (pythonSources ./tests)
              ];
            };
            build-system = [ python.pkgs.uv-build ];
            dependencies = with python.pkgs; [ fastapi jinja2 pydantic python-multipart uvicorn ];
            pythonImportsCheck = [ "rain" "rain.web" ];
            doInstallCheck = true;
            nativeInstallCheckInputs = with python.pkgs; [ pytestCheckHook httpx pkgs.util-linux ];
            # Contract tests require external host tools.
            disabledTestPaths = [ "tests/test_contract.py" ];
            postCheck = ''
              "$out/bin/rain" --help
              "$out/bin/rain-web" --help
            '';
            meta.mainProgram = "rain";
          };

          # systemd reads EnvironmentFile= from the host before entering the
          # image, so the units can keep their host-side config paths.

          portableUnits = {
            "rain.service" = ./deploy/rain.service;
            "rain-web.service" = ./deploy/rain-web.service;
            "rain-registration.socket" = ./deploy/rain-registration.socket;
            "rain-registration@.service" = "${./deploy}/rain-registration@.service";
            "rain-offboard.service" = ./deploy/rain-offboard.service;
            "rain-offboard.timer" = ./deploy/rain-offboard.timer;
          };

          portable = pkgs.portableService {
            pname = "rain";
            inherit (rain) version;
            description = project.project.description;
            homepage = "https://github.com/UTMIST/rain";
            # Nix sanitizes '@' in derivation names, but portablectl needs the
            # real template filename. Keep the derivation path sanitized and
            # override only the name used by portableService.
            units = pkgs.lib.attrValues (pkgs.lib.mapAttrs
              (name: path:
                (pkgs.writeText (pkgs.lib.replaceStrings [ "@" ] [ "-" ] name)
                  (builtins.readFile path)) // { inherit name; })
              portableUnits);
            symlinks = [
              { object = "${rain}/bin/rain"; symlink = "/opt/rain/bin/rain-sync"; }
              { object = "${rain}/bin/rain-web"; symlink = "/opt/rain/bin/rain-web"; }
              { object = "${rain}/bin/rain-registration"; symlink = "/opt/rain/bin/rain-registration"; }
              { object = "${rain}/bin/rain-offboard"; symlink = "/opt/rain/bin/rain-offboard"; }
              # Rain manages host identities and Slurm accounts, so those tools
              # come from the host via the portable profile's bind mounts.
              { object = "/usr/bin"; symlink = "/bin"; }
            ] ++ map (mount: { object = "/dev/null"; symlink = "${mount}/.keep"; }) [
              "/usr"
              "/sbin"
              "/lib"
              "/lib64"
              "/home"
              "/srv/rain-homes"
              "/var/lib/rain"
            ];
          };
        in {
          inherit rain portable;
          default = portable;
        });

      checks = forLinux (system: { inherit (self.packages.${system}) rain; });

      devShells = forLinux (system:
        let pkgs = nixpkgs.legacyPackages.${system};
        in { default = pkgs.mkShell { packages = [ pkgs.python3 pkgs.uv ]; }; });
    };
}
