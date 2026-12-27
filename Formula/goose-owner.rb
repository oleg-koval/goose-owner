class GooseOwner < Formula
  desc "Git-aware check receipts and engineering workflows for Goose CLI"
  homepage "https://github.com/oleg-koval/goose-owner"
  url "https://github.com/oleg-koval/goose-owner/releases/download/v0.2.0/goose-owner-0.2.0.zip"
  sha256 "ebc53c89cf93ddfe6bc405de8d5134e4a2816a58a94c119edf9cf3aeabcb319b"
  license "Apache-2.0"

  depends_on :macos

  def install
    libexec.install Dir["*"]
    bin.install_symlink libexec/"git-receipt"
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
    ENV["GIT_RECEIPT_STATE"] = (testpath/"state").to_s
    (testpath/"project").mkpath
    cd "project" do
      system "git", "init", "-q"
      system "git", "-c", "user.name=Demo", "-c", "user.email=demo@example.invalid", "commit", "--allow-empty", "-qm", "base"
      system bin/"git-receipt", "run", "unit", "--", "/usr/bin/true"
      assert_equal "PASS", shell_output("#{bin}/git-receipt show unit").strip
      (testpath/"project/edit").write "draft"
      assert_match "fingerprint_changed", shell_output("#{bin}/git-receipt show unit --explain", 1)
    end
    refute_predicate testpath/".local/share/goose-owner", :exist?
  end
end
