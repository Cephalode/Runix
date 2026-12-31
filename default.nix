{ pkgs ? import <nixpkgs> { }, withVinegar ? true }:
let
  python = pkgs.python3.withPackages (p: [ p.tkinter ]);
  tools = [ pkgs.xdg-utils pkgs.mesa-demos pkgs.vulkan-tools ] ++ pkgs.lib.optional withVinegar pkgs.vinegar;
in pkgs.stdenvNoCC.mkDerivation {
  pname = "runix";
  version = "0.3.0-dev";
  src = pkgs.lib.fileset.toSource {
    root = ./.;
    fileset = pkgs.lib.fileset.unions [ ./launcher.py ./runix.py ./checks.py ./icon.png ./LICENSE ./runix.desktop ];
  };
  nativeBuildInputs = [ pkgs.makeWrapper ];
  installPhase = ''
    mkdir -p $out/lib/runix $out/bin
    cp launcher.py runix.py checks.py icon.png runix.desktop $out/lib/runix/
    install -Dm644 LICENSE $out/share/licenses/runix/LICENSE
    makeWrapper ${python}/bin/python3 $out/bin/runix \
      --add-flags "$out/lib/runix/launcher.py" --set RUNIX_NIX 1 \
      --prefix PATH : ${pkgs.lib.makeBinPath tools}
    install -Dm644 icon.png $out/share/icons/hicolor/256x256/apps/io.github.Cephalode.Runix.png
    install -Dm644 runix.desktop $out/share/applications/io.github.Cephalode.Runix.desktop
  '';
  meta = {
    description = "Linux desktop launcher for Roblox Studio through Vinegar, with optional Rojo tools";
    license = pkgs.lib.licenses.mit;
    platforms = [ "x86_64-linux" ];
    mainProgram = "runix";
  };
}
