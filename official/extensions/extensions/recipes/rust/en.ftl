recipes-rust.hint.fmt = Formatting differs. Run cargo fmt --all and commit the result. Never edit formatting by hand or change rustfmt.toml.
recipes-rust.hint.lint = Clippy denied a warning. Fix the code the lint names. Never add #[allow]. An unused new pub item: use it or remove it.
recipes-rust.hint.fields = Missing fields or a changed signature after a contract type change. Regenerate first (./aopw code gen), then fill the new fields and calls in hand code and test fills.
recipes-rust.hint.gen_stale = A generated file is older than its contract. Run the generator the refusal names and commit its output; never edit a generated file by hand.
