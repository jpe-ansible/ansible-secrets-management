{
  description = "Development shell";

  inputs.nix-devenv.url = "github:dryvist/nix-devenv?ref=v0";
  # Only for CI's `nix shell --inputs-from . nixpkgs#openbao`: the policy tests need the server version that is deployed.
  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";

  outputs =
    { nix-devenv, ... }:
    {
      devShells = builtins.mapAttrs (_: shells: {
        default = shells.ansible-apps;
      }) nix-devenv.devShells;
    };
}
