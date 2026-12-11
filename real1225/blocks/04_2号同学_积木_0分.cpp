#include<bits/stdc++.h>
using namespace std;
int main(){
    int n,a[1005],b=0,c=1,ans=0;
    cin>>n;
    for(int i=1;i<=n;i++){
        cin>>a[i];
    }
    sort(a+1,a+n+1);
    for(int i=n;i>0;i--){
        for(int j=c;j<=n;j++){
            a[i]-=a[j];
            if(a[i]==0){
                break;
            }
            b++;
            c++;
            if(b==n){
                ans++;
                cout<<ans;
                return 0;
            }
        }
        ans++;
    }
    return 0;
}
