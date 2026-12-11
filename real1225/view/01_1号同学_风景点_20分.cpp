#include<bits/stdc++.h>
using namespace std;
int main(){
    int n,m,ans=0;
    cin>>n>>m;
    char a[n][m];
    for(int i=1;i<=n;i++){
        for(int j=1;j<=m;j++){
            cin>>a[i][j];
        }
    }
    for(int i=1;i<=n;i++){
        for(int j=1;j<=m;j++){
            if(a[i][j]=='.'){
                if(a[i-1][j]!='.') continue;
                if(a[i+1][j]!='.') continue;
                if(a[i][j-1]!='.') continue;
                if(a[i][j+1]!='.') continue;
                ans++;
            }
        }
    }
    cout<<ans;
    return 0;
}
