{ pkgs ? import <nixpkgs> { }, withVinegar ? true }:
let
  python = pkgs.python3.withPackages (p: [ p.tkinter ]);
  tools = [ pkgs.xdg-utils ] ++ pkgs.lib.optional withVinegar pkgs.vinegar;
in pkgs.stdenvNoCC.mkDerivation {
  pname = "studio-relay";
  version = "0.1.0";
  src = pkgs.lib.fileset.toSource {
    root = ./.;
    fileset = pkgs.lib.fileset.unions [ ./launcher.py ./relay.py ./icon.png ./studio-relay.desktop ];
  };
  nativeBuildInputs = [ pkgs.makeWrapper ];
  installPhase = ''
    mkdir -p $out/lib/studio-relay $out/bin
    cp launcher.py relay.py icon.png studio-relay.desktop $out/lib/studio-relay/
    makeWrapper ${python}/bin/python3 $out/bin/studio-relay \
      --add-flags "$out/lib/studio-relay/launcher.py" --set STUDIO_RELAY_NIX 1 \
      --prefix PATH : ${pkgs.lib.makeBinPath tools}
    install -Dm644 icon.png $out/share/icons/hicolor/256x256/apps/io.github.Cephalode.StudioRelay.png
    install -Dm644 studio-relay.desktop $out/share/applications/io.github.Cephalode.StudioRelay.desktop
  '';
  meta = {
    description = "Linux desktop launcher for Roblox Studio through Vinegar, with optional Rojo tools";
    platforms = [ "x86_64-linux" ];
    mainProgram = "studio-relay";
  };
}
