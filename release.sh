#!/bin/bash

# Universal Release Script
# This script handles the complete release workflow

set -e  # Exit on error

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

# Load project-specific configuration if it exists
if [ -f "release.config" ]; then
    # shellcheck disable=SC1091
    source release.config
else
    echo -e "${YELLOW}Warning: release.config not found, using defaults${NC}"
    PROJECT_NAME="Project"
    REGISTRY_URL="ghcr.io"
    REPO_OWNER="owner"
    REPO_NAME="repo"
    IMAGE_NAME="app"
    DEFAULT_BRANCH="main"
fi

echo -e "${GREEN}${PROJECT_NAME} Release Helper${NC}"
echo "================================"

# Check for uncommitted changes
if ! git diff-index --quiet HEAD --; then
    echo -e "${YELLOW}You have uncommitted changes:${NC}"
    git status --short
    echo ""
    read -p "Do you want to commit these changes? (y/n): " commit_changes
    
    if [ "$commit_changes" = "y" ]; then
        read -p "Enter commit message: " commit_msg
        git add .
        git commit -m "$commit_msg"
        echo -e "${GREEN}✓ Changes committed${NC}"
    else
        echo -e "${RED}Please commit or stash your changes first${NC}"
        exit 1
    fi
fi

# Get current version
CURRENT_TAG=$(git describe --tags --abbrev=0 2>/dev/null || echo "v0.0.0")
echo -e "\nCurrent version: ${YELLOW}$CURRENT_TAG${NC}"

# Parse current version
CURRENT_VERSION=${CURRENT_TAG#v}
IFS='.' read -r -a version_parts <<< "$CURRENT_VERSION"
MAJOR="${version_parts[0]:-0}"
MINOR="${version_parts[1]:-0}"
PATCH="${version_parts[2]:-0}"

# Show recent commits since last tag
echo -e "\nCommits since $CURRENT_TAG:"
echo "--------------------------------"
git log --oneline --graph --decorate $CURRENT_TAG..HEAD 2>/dev/null || git log --oneline --graph --decorate -5

# Ask for version bump type
echo -e "\n${YELLOW}What type of release is this?${NC}"
echo "1) Patch release (bug fixes)         - v$MAJOR.$MINOR.$((PATCH + 1))"
echo "2) Minor release (new features)      - v$MAJOR.$((MINOR + 1)).0"
echo "3) Major release (breaking changes)  - v$((MAJOR + 1)).0.0"
echo "4) Custom version"
echo "5) Skip versioning (just push)"

read -p "Select option (1-5): " version_choice

case $version_choice in
    1)
        NEW_VERSION="v$MAJOR.$MINOR.$((PATCH + 1))"
        ;;
    2)
        NEW_VERSION="v$MAJOR.$((MINOR + 1)).0"
        ;;
    3)
        NEW_VERSION="v$((MAJOR + 1)).0.0"
        ;;
    4)
        read -p "Enter custom version (e.g., v1.2.3): " NEW_VERSION
        if [[ ! "$NEW_VERSION" =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
            echo -e "${RED}Invalid version format. Use v1.2.3 format${NC}"
            exit 1
        fi
        ;;
    5)
        echo -e "${GREEN}Pushing changes without new version...${NC}"
        git push origin ${DEFAULT_BRANCH}
        echo -e "${GREEN}✓ Changes pushed successfully${NC}"
        exit 0
        ;;
    *)
        echo -e "${RED}Invalid option${NC}"
        exit 1
        ;;
esac

# Confirm new version
echo -e "\nNew version will be: ${GREEN}$NEW_VERSION${NC}"
read -p "Continue? (y/n): " confirm

if [ "$confirm" != "y" ]; then
    echo "Release cancelled"
    exit 0
fi

# Update version file
echo -e "\n${YELLOW}Updating version file...${NC}"
echo "__version__ = \"${NEW_VERSION#v}\"" > __version__.py
git add __version__.py
git commit -m "chore: bump version to $NEW_VERSION"
echo -e "${GREEN}✓ Version file updated${NC}"

# Create and push tag
echo -e "\n${YELLOW}Creating tag $NEW_VERSION...${NC}"
read -p "Enter tag description: " tag_message

git tag -a "$NEW_VERSION" -m "$tag_message"
echo -e "${GREEN}✓ Tag created${NC}"

# Push changes and tag
echo -e "\n${YELLOW}Pushing to remote...${NC}"
git push origin ${DEFAULT_BRANCH}
git push origin "$NEW_VERSION"

echo -e "\n${GREEN}✓ Release complete!${NC}"
echo "================================"
echo -e "Version ${GREEN}$NEW_VERSION${NC} has been released"
echo ""
echo "The CI/CD pipeline will now:"
echo "  - Build Docker image with version $NEW_VERSION"
echo "  - Push to registry as:"
echo "    - ${YELLOW}${IMAGE_NAME}:$NEW_VERSION${NC}"
echo "    - ${YELLOW}${IMAGE_NAME}:latest${NC}"
echo ""
echo "Monitor the build at: https://${REGISTRY_URL}/${REPO_OWNER}/${REPO_NAME}/actions"