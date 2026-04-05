# Universal Release Script for Windows (PowerShell)
# This script handles the complete release workflow

# Load project-specific configuration if it exists
if (Test-Path "release.config") {
    Get-Content "release.config" | Where-Object { $_ -notmatch '^#' -and $_ -match '=' } | ForEach-Object {
        $name, $value = $_ -split '=', 2
        Set-Variable -Name $name.Trim() -Value $value.Trim().Trim('"')
    }
} else {
    Write-Host "Warning: release.config not found, using defaults" -ForegroundColor Yellow
    $PROJECT_NAME = "Project"
    $REGISTRY_URL = "ghcr.io"
    $REPO_OWNER = "owner"
    $REPO_NAME = "repo"
    $IMAGE_NAME = "app"
    $DEFAULT_BRANCH = "main"
}

Write-Host "$PROJECT_NAME Release Helper" -ForegroundColor Green
Write-Host "================================"

# Check for uncommitted changes
$gitStatus = git status --porcelain
if ($gitStatus) {
    Write-Host "`nYou have uncommitted changes:" -ForegroundColor Yellow
    git status --short
    Write-Host ""
    $commitChanges = Read-Host "Do you want to commit these changes? (y/n)"
    
    if ($commitChanges -eq 'y') {
        $commitMsg = Read-Host "Enter commit message"
        git add .
        git commit -m $commitMsg
        Write-Host "✓ Changes committed" -ForegroundColor Green
    } else {
        Write-Host "Please commit or stash your changes first" -ForegroundColor Red
        exit 1
    }
}

# Get current version
try {
    $CURRENT_TAG = git describe --tags --abbrev=0 2>$null
} catch {
    $CURRENT_TAG = "v0.0.0"
}
Write-Host "`nCurrent version: " -NoNewline
Write-Host $CURRENT_TAG -ForegroundColor Yellow

# Parse current version
$CURRENT_VERSION = $CURRENT_TAG -replace '^v', ''
$versionParts = $CURRENT_VERSION -split '\.'
$MAJOR = [int]($versionParts[0] ?? 0)
$MINOR = [int]($versionParts[1] ?? 0)
$PATCH = [int]($versionParts[2] ?? 0)

# Show recent commits since last tag
Write-Host "`nCommits since ${CURRENT_TAG}:"
Write-Host "--------------------------------"
try {
    git log --oneline --graph --decorate "$CURRENT_TAG..HEAD"
} catch {
    git log --oneline --graph --decorate -5
}

# Ask for version bump type
Write-Host "`nWhat type of release is this?" -ForegroundColor Yellow
Write-Host "1) Patch release (bug fixes)         - v$MAJOR.$MINOR.$($PATCH + 1)"
Write-Host "2) Minor release (new features)      - v$MAJOR.$($MINOR + 1).0"
Write-Host "3) Major release (breaking changes)  - v$($MAJOR + 1).0.0"
Write-Host "4) Custom version"
Write-Host "5) Skip versioning (just push)"

$versionChoice = Read-Host "`nSelect option (1-5)"

switch ($versionChoice) {
    "1" { $NEW_VERSION = "v$MAJOR.$MINOR.$($PATCH + 1)" }
    "2" { $NEW_VERSION = "v$MAJOR.$($MINOR + 1).0" }
    "3" { $NEW_VERSION = "v$($MAJOR + 1).0.0" }
    "4" {
        $NEW_VERSION = Read-Host "Enter custom version (e.g., v1.2.3)"
        if ($NEW_VERSION -notmatch '^v\d+\.\d+\.\d+$') {
            Write-Host "Invalid version format. Use v1.2.3 format" -ForegroundColor Red
            exit 1
        }
    }
    "5" {
        Write-Host "`nPushing changes without new version..." -ForegroundColor Green
        git push origin $DEFAULT_BRANCH
        Write-Host "✓ Changes pushed successfully" -ForegroundColor Green
        exit 0
    }
    default {
        Write-Host "Invalid option" -ForegroundColor Red
        exit 1
    }
}

# Confirm new version
Write-Host "`nNew version will be: " -NoNewline
Write-Host $NEW_VERSION -ForegroundColor Green
$confirm = Read-Host "Continue? (y/n)"

if ($confirm -ne 'y') {
    Write-Host "Release cancelled"
    exit 0
}

# Update version file
Write-Host "`nUpdating version file..." -ForegroundColor Yellow
$versionNoPrefix = $NEW_VERSION -replace '^v', ''
"__version__ = `"$versionNoPrefix`"" | Out-File -FilePath __version__.py -Encoding utf8 -NoNewline
git add __version__.py
git commit -m "chore: bump version to $NEW_VERSION"
Write-Host "✓ Version file updated" -ForegroundColor Green

# Create and push tag
Write-Host "`nCreating tag $NEW_VERSION..." -ForegroundColor Yellow
$tagMessage = Read-Host "Enter tag description"

git tag -a $NEW_VERSION -m $tagMessage
Write-Host "✓ Tag created" -ForegroundColor Green

# Push changes and tag
Write-Host "`nPushing to remote..." -ForegroundColor Yellow
git push origin $DEFAULT_BRANCH
git push origin $NEW_VERSION

Write-Host "`n✓ Release complete!" -ForegroundColor Green
Write-Host "================================"
Write-Host "Version " -NoNewline
Write-Host $NEW_VERSION -ForegroundColor Green -NoNewline
Write-Host " has been released"
Write-Host ""
Write-Host "The CI/CD pipeline will now:"
Write-Host "  - Build Docker image with version $NEW_VERSION"
Write-Host "  - Push to registry as:"
Write-Host "    - " -NoNewline
Write-Host "${IMAGE_NAME}:$NEW_VERSION" -ForegroundColor Yellow
Write-Host "    - " -NoNewline
Write-Host "${IMAGE_NAME}:latest" -ForegroundColor Yellow
Write-Host ""
Write-Host "Monitor the build at: https://$REGISTRY_URL/$REPO_OWNER/$REPO_NAME/actions"