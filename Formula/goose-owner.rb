class GooseOwner < Formula
  desc "Git-aware check receipts and engineering workflows for Goose CLI"
  homepage "https://github.com/oleg-koval/goose-owner"
  url "https://github.com/oleg-koval/goose-owner/releases/download/v0.1.0/goose-owner-0.1.0.zip"
  sha256 "8a1145423b9901e33151c06ff953a6f831bf918d4e13cfdd19d88147eeeb4840"
  license "Apache-2.0"

  depends_on :macos

  def install
    libexec.install Dir["*"]
    (bin/"goose-owner-demo").write <<~SH
      #!/bin/bash
      exec /usr/bin/python3 -B "#{libexec}/tools/demo.py" "$@"
    SH
    (bin/"goose-owner-setup").write <<~SH
      #!/bin/bash
      exec /usr/bin/python3 -B "#{libexec}/install.py" "$@"
    SH
  end

  def caveats
    <<~EOS
      Run goose-owner-demo without a provider. No profile has been installed.
      For a fresh profile only, install stock Goose CLI, review the files under
      #{opt_libexec}, then run goose-owner-setup --check and goose-owner-setup.
      Add ~/.local/bin to PATH. Homebrew never updates or removes that profile.
    EOS
  end

  test do
    assert_match "Validated 15 recipes", shell_output("#{bin}/goose-owner-setup --check")
    assert_match '"current": false', shell_output("#{bin}/goose-owner-demo")
    refute_predicate testpath/".local/share/goose-owner", :exist?
  end
end
